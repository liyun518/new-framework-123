# -*- coding: utf-8 -*-
"""
签名请求模块 - 处理Binance API的签名请求
"""

import hmac
import hashlib
import time
import random
import json
from collections import deque
from threading import Lock
from urllib.parse import urlencode
from typing import Any, Dict, Optional, Tuple
import requests

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.session_manager import SessionManager
from core.time_sync import get_server_timestamp, get_time_sync_manager


_HTTP_TRACES = deque(maxlen=5000)
_HTTP_TRACES_LOCK = Lock()


_CIRCUIT_LOCK = Lock()
_CIRCUIT_OPEN_UNTIL_TS = 0.0
_CIRCUIT_REASON = ""


class _GlobalRateLimiter:
    def __init__(self, min_interval_ms: int = 350):
        self._lock = Lock()
        self._min_interval_ms = int(min_interval_ms)
        self._next_allowed_ts = 0.0
        self._ban_until_ts = 0.0

    def wait(self):
        while True:
            now = time.time()
            with self._lock:
                ban_until = float(self._ban_until_ts or 0.0)
                next_allowed = float(self._next_allowed_ts or 0.0)

                if now < ban_until:
                    sleep_s = max(0.0, ban_until - now)
                else:
                    sleep_s = max(0.0, next_allowed - now)
                    if sleep_s <= 0:
                        jitter = random.uniform(0.0, 0.12)
                        self._next_allowed_ts = time.time() + (self._min_interval_ms / 1000.0) + jitter
                        return
            if sleep_s > 0:
                time.sleep(min(8.0, sleep_s))

    def on_429(self):
        now = time.time()
        with self._lock:
            base = max(float(self._next_allowed_ts or 0.0), now)
            self._next_allowed_ts = base + random.uniform(4.5, 8.0)

    def on_418(self):
        now = time.time()
        with self._lock:
            self._ban_until_ts = max(float(self._ban_until_ts or 0.0), now + random.uniform(120.0, 240.0))


_RATE_LIMITER = _GlobalRateLimiter(min_interval_ms=800)


_GET_CACHE_LOCK = Lock()
_GET_CACHE: Dict[Tuple[str, Optional[str], Tuple[Tuple[str, str], ...]], Any] = {}
_GET_CACHE_TS: Dict[Tuple[str, Optional[str], Tuple[Tuple[str, str], ...]], float] = {}
_GET_CACHE_TTLS = {
    "/fapi/v2/positionRisk": 4.5,
    "/fapi/v2/account": 4.5,
    "/fapi/v1/leverageBracket": 120.0,
    "/fapi/v1/exchangeInfo": 3600.0,
    "/fapi/v1/multiAssetsMargin": 30.0,
    "/fapi/v1/positionSide/dual": 30.0,
    "/fapi/v1/ticker/24hr": 3.0,
    "/fapi/v1/ticker/price": 1.2,
    "/fapi/v1/klines": 2.0,
}


def _make_get_cache_key(endpoint: str, key: str, params: Dict) -> Tuple[str, Optional[str], Tuple[Tuple[str, str], ...]]:
    try:
        key_hint = (str(key)[-6:] if key else None)
    except Exception:
        key_hint = None
    try:
        items = []
        for k, v in (params or {}).items():
            if v is None:
                continue
            items.append((str(k), str(v)))
        items.sort()
        items_t = tuple(items)
    except Exception:
        items_t = tuple()
    return (str(endpoint or ''), key_hint, items_t)


def _get_cached_response(endpoint: str, key: str, params: Dict):
    try:
        ttl = float(_GET_CACHE_TTLS.get(str(endpoint or ''), 0.0) or 0.0)
    except Exception:
        ttl = 0.0
    if ttl <= 0:
        return None
    ck = _make_get_cache_key(endpoint, key, params)
    try:
        now = float(time.time())
    except Exception:
        now = 0.0
    try:
        with _GET_CACHE_LOCK:
            ts = float(_GET_CACHE_TS.get(ck, 0.0) or 0.0)
            if now > 0 and ts > 0 and (now - ts) < ttl:
                return _GET_CACHE.get(ck)
    except Exception:
        return None
    return None


def _set_cached_response(endpoint: str, key: str, params: Dict, payload) -> None:
    try:
        ttl = float(_GET_CACHE_TTLS.get(str(endpoint or ''), 0.0) or 0.0)
    except Exception:
        ttl = 0.0
    if ttl <= 0:
        return
    ck = _make_get_cache_key(endpoint, key, params)
    try:
        with _GET_CACHE_LOCK:
            _GET_CACHE[ck] = payload
            _GET_CACHE_TS[ck] = float(time.time())
    except Exception:
        return


def is_circuit_open() -> bool:
    try:
        with _CIRCUIT_LOCK:
            return time.time() < float(_CIRCUIT_OPEN_UNTIL_TS or 0.0)
    except Exception:
        return False


def open_circuit(reason: str, cooldown_seconds: float = 180.0) -> None:
    try:
        cd = float(cooldown_seconds or 0)
    except Exception:
        cd = 180.0
    try:
        with _CIRCUIT_LOCK:
            global _CIRCUIT_OPEN_UNTIL_TS, _CIRCUIT_REASON
            _CIRCUIT_OPEN_UNTIL_TS = max(float(_CIRCUIT_OPEN_UNTIL_TS or 0.0), time.time() + max(5.0, cd))
            _CIRCUIT_REASON = str(reason or '').strip()[:200]
    except Exception:
        return


def get_circuit_reason() -> str:
    try:
        with _CIRCUIT_LOCK:
            return str(_CIRCUIT_REASON or '')
    except Exception:
        return ''


def _is_insufficient_margin_error(payload: Dict) -> bool:
    try:
        if not isinstance(payload, dict):
            return False
        code = payload.get('code')
        try:
            code_i = int(code)
        except Exception:
            code_i = None
        if code_i in (-2019, -2010):
            return True
        msg = str(payload.get('msg') or payload.get('message') or '').lower()
        if not msg:
            return False
        needles = (
            'insufficient margin',
            'margin is insufficient',
            'insufficient balance',
            'not enough balance',
            'not sufficient balance',
            'available balance',
            '保证金不足',
            '余额不足',
        )
        return any(n in msg for n in needles)
    except Exception:
        return False


def _sanitize_params(params: Dict) -> Dict:
    try:
        if not isinstance(params, dict):
            return {}
        out = dict(params)
        if "signature" in out:
            out["signature"] = "***"
        return out
    except Exception:
        return {}


def _is_timestamp_error(payload: Dict) -> bool:
    try:
        if not isinstance(payload, dict):
            return False
        code = payload.get('code')
        try:
            if int(code) == -1021:
                return True
        except Exception:
            pass
        msg = str(payload.get('msg') or payload.get('message') or '').lower()
        if not msg:
            return False
        if 'timestamp' not in msg:
            return False
        return ('ahead' in msg) or ('behind' in msg)
    except Exception:
        return False


def _force_time_sync():
    try:
        mgr = get_time_sync_manager()
    except Exception:
        mgr = None
    try:
        if mgr is not None and hasattr(mgr, 'sync_with_server'):
            mgr.sync_with_server(force=True)
    except Exception:
        pass


def add_http_trace(trace: Dict) -> None:
    try:
        with _HTTP_TRACES_LOCK:
            _HTTP_TRACES.append(trace)
    except Exception:
        pass


def get_http_traces() -> list:
    try:
        with _HTTP_TRACES_LOCK:
            return list(_HTTP_TRACES)
    except Exception:
        return []


def clear_http_traces() -> None:
    try:
        with _HTTP_TRACES_LOCK:
            _HTTP_TRACES.clear()
    except Exception:
        pass


def random_delay(min_ms: int = 100, max_ms: int = 500):
    """随机延迟，避免过于频繁的请求"""
    delay_ms = random.randint(min_ms, max_ms)
    time.sleep(delay_ms / 1000.0)


def generate_signature(params: Dict, secret: str) -> str:
    """生成HMAC SHA256签名"""
    sorted_params = sorted(params.items())
    query_string = urlencode(sorted_params)
    signature = hmac.new(
        secret.encode('utf-8'),
        query_string.encode('utf-8'),
        hashlib.sha256
    ).hexdigest()
    return signature


def public_get(endpoint: str, params: Dict = None, *, timeout: int = 20, max_retries: int = 2):
    if params is None:
        params_in = {}
    else:
        try:
            params_in = dict(params)
        except Exception:
            params_in = {}

    try:
        cached = _get_cached_response(endpoint, None, params_in)
        if cached is not None:
            return cached
    except Exception:
        pass

    try:
        if is_circuit_open():
            return {"code": -1, "msg": f"CIRCUIT_OPEN: {get_circuit_reason()}"}
    except Exception:
        pass

    session = SessionManager.get_direct_session()
    base_url = "https://fapi.binance.com"
    url = f"{base_url}{endpoint}"

    for attempt in range(max_retries + 1):
        try:
            if attempt > 0:
                backoff_time = (2 ** attempt) + random.uniform(0, 1)
                time.sleep(backoff_time)
            if attempt == 0:
                random_delay(200, 800)
            try:
                _RATE_LIMITER.wait()
            except Exception:
                pass

            t0 = time.time()
            response = session.get(url, params=params_in, timeout=int(timeout or 20))
            elapsed_ms = int((time.time() - t0) * 1000)
            add_http_trace({
                "ts": time.time(),
                "method": "GET",
                "endpoint": endpoint,
                "url": url,
                "key_hint": None,
                "params": _sanitize_params(params_in),
                "status": response.status_code,
                "elapsed_ms": elapsed_ms,
                "body": (response.text or "")[:1000],
            })

            if response.status_code == 429:
                try:
                    _RATE_LIMITER.on_429()
                except Exception:
                    pass
                try:
                    open_circuit("PUBLIC_429", cooldown_seconds=15.0)
                except Exception:
                    pass
                time.sleep(5)
                continue
            if response.status_code == 418:
                try:
                    _RATE_LIMITER.on_418()
                except Exception:
                    pass
                try:
                    open_circuit("PUBLIC_418", cooldown_seconds=240.0)
                except Exception:
                    pass
                return {}
            if response.status_code == 403:
                try:
                    open_circuit("PUBLIC_403", cooldown_seconds=120.0)
                except Exception:
                    pass
                return {}

            if not (200 <= response.status_code < 300):
                try:
                    return response.json()
                except Exception:
                    text = (response.text or '').strip()
                    return {"code": response.status_code, "msg": text or "请求失败"}

            try:
                payload = response.json() if response.ok else {}
            except Exception:
                payload = {}

            try:
                _set_cached_response(endpoint, None, params_in, payload)
            except Exception:
                pass
            return payload
        except requests.exceptions.RequestException as e:
            add_http_trace({
                "ts": time.time(),
                "method": "GET",
                "endpoint": endpoint,
                "url": url,
                "key_hint": None,
                "params": _sanitize_params(params_in),
                "status": None,
                "elapsed_ms": None,
                "error": str(e),
            })
            if attempt < max_retries:
                time.sleep(2 ** attempt)
                continue
            try:
                msg = str(e)
                if '443' in msg or 'SSLError' in msg or 'SSL' in msg or 'waf' in msg.lower():
                    open_circuit(f"PUBLIC_NET_ERR:{msg}", cooldown_seconds=180.0)
            except Exception:
                pass
            return {}
        except Exception:
            return {}
    return {}


def signed_get(endpoint: str, params: Dict = None, key: str = None,
               secret: str = None, max_retries: int = 2) -> Dict:
    """
    签名GET请求
    
    Args:
        endpoint: API端点
        params: 请求参数
        key: API Key
        secret: API Secret
        max_retries: 最大重试次数
    """
    if params is None:
        params_in = {}
    else:
        try:
            params_in = dict(params)
        except Exception:
            params_in = {}
    if key is None or secret is None:
        return {}

    try:
        cached = _get_cached_response(endpoint, key, params_in)
        if cached is not None:
            return cached
    except Exception:
        pass

    try:
        if is_circuit_open():
            return {"code": -1, "msg": f"CIRCUIT_OPEN: {get_circuit_reason()}"}
    except Exception:
        pass
    
    session = SessionManager.get_direct_session()
    
    for attempt in range(max_retries + 1):
        try:
            if attempt > 0:
                backoff_time = (2 ** attempt) + random.uniform(0, 1)
                time.sleep(backoff_time)
            
            params_copy = dict(params_in)
            params_copy["timestamp"] = get_server_timestamp()
            params_copy["recvWindow"] = 60000
            
            query = urlencode(params_copy)
            signature = hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()
            params_copy["signature"] = signature
            
            headers = {
                "X-MBX-APIKEY": key,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }
            
            base_url = "https://fapi.binance.com"
            url = f"{base_url}{endpoint}"
            
            if attempt == 0:
                random_delay(200, 800)
            
            try:
                _RATE_LIMITER.wait()
            except Exception:
                pass

            t0 = time.time()
            response = session.get(url, params=params_copy, headers=headers, timeout=20)
            elapsed_ms = int((time.time() - t0) * 1000)

            add_http_trace({
                "ts": time.time(),
                "method": "GET",
                "endpoint": endpoint,
                "url": url,
                "key_hint": (str(key)[-6:] if key else None),
                "params": _sanitize_params(params_copy),
                "status": response.status_code,
                "elapsed_ms": elapsed_ms,
                "body": (response.text or "")[:1000],
            })

            # 400类错误：通常是参数/签名问题；但 -1021 需要强制校时后重试
            if response.status_code == 400:
                try:
                    payload0 = response.json()
                except Exception:
                    text = (response.text or '').strip()
                    payload0 = {"code": 400, "msg": text or "Bad Request"}
                if _is_timestamp_error(payload0) and attempt < max_retries:
                    _force_time_sync()
                    time.sleep(0.25)
                    continue
                try:
                    _set_cached_response(endpoint, key, params_in, payload0)
                except Exception:
                    pass
                return payload0
            
            if response.status_code == 429:
                print(f"请求过于频繁，等待后重试 (尝试 {attempt+1}/{max_retries+1})")
                try:
                    _RATE_LIMITER.on_429()
                except Exception:
                    pass
                try:
                    open_circuit("HTTP_429", cooldown_seconds=15.0)
                except Exception:
                    pass
                time.sleep(5)
                continue
            elif response.status_code == 418:
                print("IP已被禁止访问")
                try:
                    _RATE_LIMITER.on_418()
                except Exception:
                    pass
                try:
                    open_circuit("HTTP_418", cooldown_seconds=240.0)
                except Exception:
                    pass
                return {}
            elif response.status_code == 403:
                print("访问被拒绝")
                try:
                    open_circuit("HTTP_403", cooldown_seconds=120.0)
                except Exception:
                    pass
                return {}

            if not (200 <= response.status_code < 300):
                try:
                    return response.json()
                except Exception:
                    text = (response.text or '').strip()
                    return {"code": response.status_code, "msg": text or "请求失败"}

            try:
                payload = response.json() if response.ok else {}
            except Exception:
                payload = {}

            if _is_timestamp_error(payload) and attempt < max_retries:
                _force_time_sync()
                time.sleep(0.25)
                continue
            try:
                if _is_insufficient_margin_error(payload):
                    open_circuit("INSUFFICIENT_MARGIN", cooldown_seconds=600.0)
            except Exception:
                pass
            try:
                # Binance: -1003 too many requests
                if isinstance(payload, dict) and str(payload.get('code')) in ('-1003',):
                    _RATE_LIMITER.on_429()
            except Exception:
                pass
            try:
                _set_cached_response(endpoint, key, params_in, payload)
            except Exception:
                pass
            return payload
            
        except requests.exceptions.RequestException as e:
            add_http_trace({
                "ts": time.time(),
                "method": "GET",
                "endpoint": endpoint,
                "url": f"https://fapi.binance.com{endpoint}",
                "key_hint": (str(key)[-6:] if key else None),
                "params": _sanitize_params(params_in),
                "status": None,
                "elapsed_ms": None,
                "error": str(e),
            })
            if attempt < max_retries:
                print(f"GET请求失败，准备重试 (尝试 {attempt+1}/{max_retries+1}): {e}")
                time.sleep(2 ** attempt)
            else:
                print(f"GET请求最终失败: {e}")
                try:
                    msg = str(e)
                    if '443' in msg or 'SSLError' in msg or 'SSL' in msg or 'waf' in msg.lower():
                        open_circuit(f"NET_ERR:{msg}", cooldown_seconds=180.0)
                except Exception:
                    pass
                return {}
        except Exception as e:
            print(f"GET请求异常: {e}")
            return {}
    
    return {}


def signed_post(endpoint: str, params: Dict = None, key: str = None,
                secret: str = None, max_retries: int = 2) -> Dict:
    """
    签名POST请求
    
    Args:
        endpoint: API端点
        params: 请求参数
        key: API Key
        secret: API Secret
        max_retries: 最大重试次数
    """
    if params is None:
        params = {}
    if key is None or secret is None:
        return {"code": -1, "msg": "API密钥为空"}

    try:
        if is_circuit_open():
            return {"code": -1, "msg": f"CIRCUIT_OPEN: {get_circuit_reason()}"}
    except Exception:
        pass
    
    session = SessionManager.get_direct_session()
    
    for attempt in range(max_retries + 1):
        try:
            if attempt > 0:
                backoff_time = (2 ** attempt) + random.uniform(0, 1)
                time.sleep(backoff_time)
            
            params_copy = params.copy()
            params_copy["timestamp"] = get_server_timestamp()
            params_copy["recvWindow"] = 60000
            params_copy = {k: v for k, v in params_copy.items() if v is not None}
            
            sorted_params = sorted(params_copy.items())
            query_parts = []
            for key_param, value in sorted_params:
                if isinstance(value, (int, float)):
                    value = str(value)
                query_parts.append(f"{key_param}={value}")
            query_string = '&'.join(query_parts)
            
            signature = hmac.new(
                secret.encode('utf-8'),
                query_string.encode('utf-8'),
                hashlib.sha256
            ).hexdigest()
            
            final_query_string = f"{query_string}&signature={signature}"
            
            headers = {
                "X-MBX-APIKEY": key,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Content-Type": "application/x-www-form-urlencoded"
            }
            
            base_url = "https://fapi.binance.com"
            url = f"{base_url}{endpoint}"
            
            if attempt == 0:
                random_delay(300, 1000)

            try:
                _RATE_LIMITER.wait()
            except Exception:
                pass
            
            t0 = time.time()
            response = session.post(url, data=final_query_string, headers=headers, timeout=20)
            elapsed_ms = int((time.time() - t0) * 1000)

            add_http_trace({
                "ts": time.time(),
                "method": "POST",
                "endpoint": endpoint,
                "url": url,
                "key_hint": (str(key)[-6:] if key else None),
                "params": _sanitize_params(params_copy),
                "status": response.status_code,
                "elapsed_ms": elapsed_ms,
                "body": (response.text or "")[:1000],
            })

            # 400类错误：通常是参数/签名问题；但 -1021 需要强制校时后重试
            if response.status_code == 400:
                try:
                    payload0 = response.json()
                except Exception:
                    text = (response.text or '').strip()
                    payload0 = {"code": 400, "msg": text or "Bad Request"}
                if _is_timestamp_error(payload0) and attempt < max_retries:
                    _force_time_sync()
                    time.sleep(0.25)
                    continue
                return payload0

            if response.status_code == 429:
                print(f"请求过于频繁，等待后重试 (尝试 {attempt+1}/{max_retries+1})")
                try:
                    _RATE_LIMITER.on_429()
                except Exception:
                    pass
                try:
                    open_circuit("POST_429", cooldown_seconds=15.0)
                except Exception:
                    pass
                time.sleep(5)
                continue
            elif response.status_code == 418:
                print("IP已被禁止访问")
                try:
                    _RATE_LIMITER.on_418()
                except Exception:
                    pass
                try:
                    open_circuit("POST_418", cooldown_seconds=240.0)
                except Exception:
                    pass
                return {"code": 418, "msg": "IP已被禁止访问"}
            elif response.status_code == 403:
                print("访问被拒绝")
                try:
                    open_circuit("POST_403", cooldown_seconds=120.0)
                except Exception:
                    pass
                return {"code": -1, "msg": "访问被拒绝"}

            if not (200 <= response.status_code < 300):
                try:
                    return response.json()
                except Exception:
                    text = (response.text or '').strip()
                    return {"code": response.status_code, "msg": text or "请求失败"}

            try:
                payload = response.json() if response.ok else {}
            except Exception:
                payload = {}

            if _is_timestamp_error(payload) and attempt < max_retries:
                _force_time_sync()
                time.sleep(0.25)
                continue
            try:
                # Binance: -1003 too many requests
                if isinstance(payload, dict) and str(payload.get('code')) in ('-1003',):
                    _RATE_LIMITER.on_429()
            except Exception:
                pass
            return payload
            
        except requests.exceptions.HTTPError as http_err:
            if attempt < max_retries:
                print(f"HTTP错误，准备重试 (尝试 {attempt+1}/{max_retries+1}): {http_err}")
                time.sleep(2 ** attempt)
            else:
                try:
                    if hasattr(http_err.response, 'json'):
                        return http_err.response.json()
                except:
                    pass
                return {"code": -1, "msg": str(http_err)}
        except requests.exceptions.RequestException as e:
            add_http_trace({
                "ts": time.time(),
                "method": "POST",
                "endpoint": endpoint,
                "url": f"https://fapi.binance.com{endpoint}",
                "key_hint": (str(key)[-6:] if key else None),
                "params": _sanitize_params(params),
                "status": None,
                "elapsed_ms": None,
                "error": str(e),
            })
            if attempt < max_retries:
                print(f"POST请求失败，准备重试 (尝试 {attempt+1}/{max_retries+1}): {e}")
                time.sleep(2 ** attempt)
            else:
                print(f"POST请求最终失败: {e}")
                try:
                    msg = str(e)
                    if '443' in msg or 'SSLError' in msg or 'SSL' in msg or 'waf' in msg.lower():
                        open_circuit(f"POST_NET_ERR:{msg}", cooldown_seconds=180.0)
                except Exception:
                    pass
                return {"code": -1, "msg": str(e)}
        except Exception as e:
            print(f"POST请求异常: {e}")
            return {"code": -1, "msg": str(e)}
    
    return {"code": -1, "msg": "请求失败"}


def create_listen_key(key: str, max_retries: int = 2) -> str:
    if not key:
        return ""

    session = SessionManager.get_direct_session()
    base_url = "https://fapi.binance.com"
    url = f"{base_url}/fapi/v1/listenKey"

    headers = {
        "X-MBX-APIKEY": key,
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    for attempt in range(max_retries + 1):
        try:
            if attempt > 0:
                backoff_time = (2 ** attempt) + random.uniform(0, 1)
                time.sleep(backoff_time)

            try:
                _RATE_LIMITER.wait()
            except Exception:
                pass
            response = session.post(url, headers=headers, timeout=10)
            response.raise_for_status()
            data = response.json() if response.ok else {}
            return str(data.get("listenKey", ""))

        except Exception:
            if attempt >= max_retries:
                return ""

    return ""


def keepalive_listen_key(key: str, listen_key: str, max_retries: int = 1) -> bool:
    if not key or not listen_key:
        return False

    session = SessionManager.get_direct_session()
    base_url = "https://fapi.binance.com"
    url = f"{base_url}/fapi/v1/listenKey"

    headers = {
        "X-MBX-APIKEY": key,
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Content-Type": "application/x-www-form-urlencoded",
    }

    for attempt in range(max_retries + 1):
        try:
            if attempt > 0:
                time.sleep(1 + random.uniform(0, 1))

            try:
                _RATE_LIMITER.wait()
            except Exception:
                pass
            response = session.put(url, data=f"listenKey={listen_key}", headers=headers, timeout=10)
            return response.status_code == 200
        except Exception:
            if attempt >= max_retries:
                return False

    return False


def build_ws_api_signed_params(params: Dict, api_key: str, api_secret: str) -> Dict:
    if params is None:
        params = {}
    if not api_key or not api_secret:
        return {}

    params_copy = params.copy()
    params_copy["apiKey"] = api_key
    params_copy["timestamp"] = get_server_timestamp()
    params_copy = {k: v for k, v in params_copy.items() if v is not None}
    params_copy["signature"] = generate_signature(params_copy, api_secret)
    return params_copy


def signed_delete(endpoint: str, params: Dict = None, key: str = None,
                  secret: str = None, max_retries: int = 2) -> Dict:
    """
    签名DELETE请求
    
    Args:
        endpoint: API端点
        params: 请求参数
        key: API Key
        secret: API Secret
        max_retries: 最大重试次数
    """
    if params is None:
        params = {}
    if key is None or secret is None:
        return {"code": -1, "msg": "API密钥为空"}
    
    session = SessionManager.get_direct_session()
    
    for attempt in range(max_retries + 1):
        try:
            if attempt > 0:
                backoff_time = (2 ** attempt) + random.uniform(0, 1)
                time.sleep(backoff_time)

            # 注意：Binance 的签名必须与“实际发送的 querystring”一致。
            # 这里不要对参数排序（sorted），否则可能导致 -1022（签名无效）。
            params_copy = dict(params or {})
            try:
                params_copy.pop('signature', None)
            except Exception:
                pass
            params_copy["timestamp"] = get_server_timestamp()
            params_copy["recvWindow"] = 60000

            query = urlencode(params_copy)
            signature = hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()
            params_copy["signature"] = signature
            
            headers = {
                "X-MBX-APIKEY": key,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }
            
            base_url = "https://fapi.binance.com"
            url = f"{base_url}{endpoint}"

            try:
                _RATE_LIMITER.wait()
            except Exception:
                pass
            
            t0 = time.time()
            response = session.delete(url, params=params_copy, headers=headers, timeout=20)
            elapsed_ms = int((time.time() - t0) * 1000)

            add_http_trace({
                "ts": time.time(),
                "method": "DELETE",
                "endpoint": endpoint,
                "url": url,
                "params": _sanitize_params(params_copy),
                "status": response.status_code,
                "elapsed_ms": elapsed_ms,
                "body": (response.text or "")[:1000],
            })
            
            if response.status_code == 429:
                try:
                    _RATE_LIMITER.on_429()
                except Exception:
                    pass
                return {"code": 429, "msg": response.text}
            if response.status_code == 418:
                try:
                    _RATE_LIMITER.on_418()
                except Exception:
                    pass
                return {"code": 418, "msg": response.text}

            # Binance 常见错误会以 JSON 返回（HTTP 400/401/403...），需要解析出真实 code/msg
            try:
                if response.status_code == 200:
                    payload = response.json()
                else:
                    try:
                        payload = response.json()
                    except Exception:
                        payload = {"code": response.status_code, "msg": response.text}
                    # 兜底：若JSON里没code则补HTTP状态码
                    try:
                        if isinstance(payload, dict) and payload.get('code') is None:
                            payload['code'] = response.status_code
                    except Exception:
                        pass
            except Exception:
                payload = {"code": response.status_code, "msg": response.text}

            try:
                if isinstance(payload, dict) and str(payload.get('code')) in ('-1003',):
                    _RATE_LIMITER.on_429()
            except Exception:
                pass

            if _is_timestamp_error(payload) and attempt < max_retries:
                _force_time_sync()
                time.sleep(0.25)
                continue
            return payload
                
        except Exception as e:
            add_http_trace({
                "ts": time.time(),
                "method": "DELETE",
                "endpoint": endpoint,
                "url": f"https://fapi.binance.com{endpoint}",
                "params": _sanitize_params(params),
                "status": None,
                "elapsed_ms": None,
                "error": str(e),
            })
            if attempt < max_retries:
                time.sleep(2 ** attempt)
            else:
                return {"code": -1, "msg": str(e)}
    
    return {"code": -1, "msg": "DELETE请求失败"}


def signed_algo_post(endpoint: str, params: Dict = None, key: str = None,
                     secret: str = None, max_retries: int = 2, 
                     proxies: Dict = None, logger=None) -> Dict:
    """
    签名算法订单POST请求 - 使用专用算法订单域名
    
    Args:
        endpoint: API端点
        params: 请求参数
        key: API Key
        secret: API Secret
        max_retries: 最大重试次数
        proxies: 代理配置
        logger: 日志适配器
    """
    if params is None:
        params = {}
    if key is None or secret is None:
        return {"code": -1, "msg": "API密钥为空"}
    
    # Algo接口默认不读取系统/环境代理（避免路由器代理 + 本机代理叠加造成死循环）。
    # 如需代理，请显式传入proxies。
    if proxies is not None:
        session = SessionManager.get_proxy_session(proxies)
    else:
        session = requests.Session()
        session.trust_env = False
    
    for attempt in range(max_retries + 1):
        try:
            if attempt > 0:
                backoff_time = (2 ** attempt) + random.uniform(0, 1)
                time.sleep(backoff_time)
            
            params_copy = params.copy()
            params_copy["timestamp"] = get_server_timestamp()
            params_copy["recvWindow"] = 60000
            params_copy = {k: v for k, v in params_copy.items() if v is not None}
            
            sorted_params = sorted(params_copy.items())
            query_parts = []
            for key_param, value in sorted_params:
                if isinstance(value, (int, float)):
                    value = str(value)
                query_parts.append(f"{key_param}={value}")
            query_string = '&'.join(query_parts)
            
            signature = hmac.new(
                secret.encode('utf-8'),
                query_string.encode('utf-8'),
                hashlib.sha256
            ).hexdigest()
            
            final_query_string = f"{query_string}&signature={signature}"
            
            headers = {
                "X-MBX-APIKEY": key,
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Content-Type": "application/x-www-form-urlencoded"
            }
            
            # 算法订单使用官方合约域名
            base_url = "https://fapi.binance.com"
            url = f"{base_url}{endpoint}"
            
            if attempt == 0:
                random_delay(300, 1000)

            try:
                _RATE_LIMITER.wait()
            except Exception:
                pass
            
            response = session.post(url, data=final_query_string, headers=headers, timeout=20)

            if response.status_code == 429:
                try:
                    _RATE_LIMITER.on_429()
                except Exception:
                    pass
                time.sleep(5)
                continue
            if response.status_code == 418:
                try:
                    _RATE_LIMITER.on_418()
                except Exception:
                    pass
                return {"code": 418, "msg": "IP已被禁止访问"}
            
            # 检查WAF拦截
            waf_action = response.headers.get("x-amzn-waf-action", "")
            x_cache = response.headers.get("X-Cache", "")
            
            if waf_action or ("cloudfront" in str(x_cache).lower()):
                # WAF拦截时不要回退到标准域名（会触发-4120），直接提示用户开启代理/网络环境
                if logger:
                    try:
                        body_snip = (response.text or "").strip().replace("\n", " ")[:300]
                    except Exception:
                        body_snip = ""
                    logger.log(
                        f"[ALGO] WAF拦截：status={response.status_code} waf={waf_action} x-cache={x_cache} body={body_snip}"
                    )
                    logger.log("[ALGO] 提示：如需走代理，请在代码/配置中显式传入proxies，避免读取系统代理造成循环")
                return {"code": -1, "msg": "ALGO_WAF_BLOCKED"}
            
            # 处理202状态码和空响应
            if response.status_code == 202 and not response.text.strip():
                return {"code": 202, "msg": "Order accepted", "status": "ACCEPTED"}
            
            try:
                payload = response.json()
            except:
                if 200 <= response.status_code < 300:
                    payload = {"code": response.status_code, "msg": "Order processed"}
                else:
                    response.raise_for_status()

            try:
                if _is_insufficient_margin_error(payload):
                    open_circuit("INSUFFICIENT_MARGIN", cooldown_seconds=600.0)
            except Exception:
                pass

            try:
                if isinstance(payload, dict) and str(payload.get('code')) in ('-1003',):
                    _RATE_LIMITER.on_429()
            except Exception:
                pass
            return payload
            
        except Exception as e:
            if attempt < max_retries:
                time.sleep(2 ** attempt)
            else:
                return {"code": -1, "msg": str(e)}
    
    return {"code": -1, "msg": "Algo请求失败"}


def fast_post(endpoint: str, params: Dict = None, key: str = None, 
              secret: str = None) -> Dict:
    """快速POST请求，用于锁仓等需要快速响应的操作"""
    if params is None:
        params = {}
    if key is None or secret is None:
        return {"code": -1, "msg": "API密钥为空"}

    try:
        if is_circuit_open():
            return {"code": -1, "msg": f"CIRCUIT_OPEN: {get_circuit_reason()}"}
    except Exception:
        pass
    
    try:
        try:
            is_market = False
            try:
                is_market = str(params.get('type') or '').upper().strip() == 'MARKET'
            except Exception:
                is_market = False
            if endpoint == '/fapi/v1/order' and is_market:
                random_delay(20, 80)
            else:
                random_delay(300, 1000)
        except Exception:
            pass

        try:
            is_market = False
            try:
                is_market = str(params.get('type') or '').upper().strip() == 'MARKET'
            except Exception:
                is_market = False
            if not (endpoint == '/fapi/v1/order' and is_market):
                _RATE_LIMITER.wait()
        except Exception:
            pass
        
        params["timestamp"] = get_server_timestamp()
        params["recvWindow"] = 10000
        
        query = urlencode(params)
        signature = hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()
        params["signature"] = signature
        
        headers = {
            "X-MBX-APIKEY": key,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }
        
        base_url = "https://fapi.binance.com"
        url = f"{base_url}{endpoint}"
        
        session = SessionManager.get_direct_session()
        t0 = time.time()
        response = session.post(url, params=params, headers=headers, timeout=15)
        elapsed_ms = int((time.time() - t0) * 1000)

        add_http_trace({
            "ts": time.time(),
            "method": "FAST_POST",
            "endpoint": endpoint,
            "url": url,
            "params": _sanitize_params(params),
            "status": response.status_code,
            "elapsed_ms": elapsed_ms,
            "body": (response.text or "")[:1000],
        })
        
        if response.status_code == 429:
            try:
                _RATE_LIMITER.on_429()
            except Exception:
                pass
            try:
                open_circuit("FAST_POST_429", cooldown_seconds=15.0)
            except Exception:
                pass
            return {"code": -1, "msg": "请求过于频繁"}
        elif response.status_code == 418:
            try:
                _RATE_LIMITER.on_418()
            except Exception:
                pass
            try:
                open_circuit("FAST_POST_418", cooldown_seconds=240.0)
            except Exception:
                pass
            return {"code": -1, "msg": "IP已被禁止访问"}
        elif response.status_code == 403:
            try:
                open_circuit("FAST_POST_403", cooldown_seconds=120.0)
            except Exception:
                pass
        
        try:
            payload = response.json()
        except Exception:
            text = (response.text or '').strip()
            if text:
                payload = {"code": response.status_code, "msg": text}
            else:
                payload = {"code": response.status_code, "msg": "请求失败"}

        # fast_post 不带重试循环，但遇到 -1021 时强制校时并再试一次（仅一次）
        try:
            if _is_timestamp_error(payload):
                _force_time_sync()
                time.sleep(0.22)
                try:
                    params.pop('signature', None)
                except Exception:
                    pass
                params["timestamp"] = get_server_timestamp()
                params["recvWindow"] = 10000
                query = urlencode(params)
                signature = hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()
                params["signature"] = signature
                response = session.post(url, params=params, headers=headers, timeout=15)
                add_http_trace({
                    "ts": time.time(),
                    "method": "FAST_POST",
                    "endpoint": endpoint,
                    "url": url,
                    "params": _sanitize_params(params),
                    "status": response.status_code,
                    "elapsed_ms": None,
                    "body": (response.text or "")[:1000],
                })
                try:
                    payload = response.json()
                except Exception:
                    text = (response.text or '').strip()
                    payload = {"code": response.status_code, "msg": text or "请求失败"}
        except Exception:
            pass

        try:
            if _is_insufficient_margin_error(payload):
                open_circuit("INSUFFICIENT_MARGIN", cooldown_seconds=600.0)
        except Exception:
            pass

        try:
            if isinstance(payload, dict) and str(payload.get('code')) in ('-1003',):
                _RATE_LIMITER.on_429()
        except Exception:
            pass

        return payload
        
    except Exception as e:
        add_http_trace({
            "ts": time.time(),
            "method": "FAST_POST",
            "endpoint": endpoint,
            "url": f"https://fapi.binance.com{endpoint}",
            "params": _sanitize_params(params),
            "status": None,
            "elapsed_ms": None,
            "error": str(e),
        })
        try:
            msg = str(e)
            if '443' in msg or 'SSLError' in msg or 'SSL' in msg or 'waf' in msg.lower():
                open_circuit(f"FAST_POST_NET_ERR:{msg}", cooldown_seconds=180.0)
        except Exception:
            pass
        return {"code": -1, "msg": str(e)}
