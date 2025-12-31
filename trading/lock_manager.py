# -*- coding: utf-8 -*-
"""
锁仓管理器 - 处理锁仓操作
"""

import math
import time
from typing import Dict, List, Optional
from PyQt5.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal
from concurrent.futures import ThreadPoolExecutor

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.signed_requests import signed_get, fast_post, is_circuit_open, get_circuit_reason, open_circuit
from core.session_manager import SessionManager
from utils.helpers import safe_float, fix_symbol

from trading.closing_strategy import ClosingStrategy
from core.precision_manager import PrecisionManager


class LockTaskSignals(QObject):
    """锁仓任务信号"""
    progress = pyqtSignal(int, int)  # 当前进度, 总任务数
    finished = pyqtSignal()
    success = pyqtSignal(str)  # symbol
    failed = pyqtSignal(str, str)  # symbol, error
    stop_loss_placed = pyqtSignal(str, str, float)  # symbol, position_side, stop_price


class LockTask(QRunnable):
    """锁仓任务"""
    
    def __init__(self, symbol: str, api_manager, ws_manager, leverage: int, 
                 capital: float, logger, task_id: int, total_tasks: int,
                 need_long_qty: float = 0.0, need_short_qty: float = 0.0,
                 stop_loss_u: float = 1.0, pair_cooldown_sec: float = 2.0):
        super().__init__()
        self.symbol = symbol
        self.api_manager = api_manager
        self.ws_manager = ws_manager
        self.leverage = leverage
        self.capital = capital
        self.logger = logger
        self.task_id = task_id
        self.total_tasks = total_tasks
        self.signals = LockTaskSignals()
        self.need_long_qty = need_long_qty
        self.need_short_qty = need_short_qty
        try:
            self.stop_loss_u = float(stop_loss_u) if stop_loss_u is not None else 1.0
        except Exception:
            self.stop_loss_u = 1.0
        self.pair_cooldown_sec = float(pair_cooldown_sec or 2.0)
    
    def run(self):
        """执行锁仓任务"""
        try:
            self.signals.progress.emit(self.task_id + 1, self.total_tasks)

            try:
                self._last_error = None
            except Exception:
                pass

            result = self._lock_one(self.symbol)

            if result:
                self.signals.success.emit(self.symbol)
            else:
                err = None
                try:
                    err = getattr(self, '_last_error', None)
                except Exception:
                    err = None
                self.signals.failed.emit(self.symbol, err or "锁仓失败")
                
        except Exception as e:
            self.signals.failed.emit(self.symbol, str(e))
        finally:
            self.signals.finished.emit()
    
    def _lock_one(self, symbol: str) -> bool:
        """锁仓核心逻辑"""
        sym = fix_symbol(symbol)

        def _fail(reason: str) -> bool:
            try:
                self._last_error = reason
            except Exception:
                pass
            if self.logger:
                try:
                    self.logger.log(f"❌ 【{sym}】锁仓失败: {reason}")
                except Exception:
                    pass
            return False
        
        try:
            if is_circuit_open():
                return _fail(f"风控熔断中，停止锁仓: {get_circuit_reason()}")
        except Exception:
            pass

        key_long, secret_long = (None, None)
        key_short, secret_short = (None, None)
        try:
            key_long, secret_long = self.api_manager.next_trade_api()
        except Exception:
            key_long, secret_long = (None, None)
        try:
            key_short, secret_short = self.api_manager.next_trade_api()
        except Exception:
            key_short, secret_short = (None, None)

        if not key_long or not secret_long:
            return _fail("无可用交易API")
        if not key_short or not secret_short:
            key_short, secret_short = key_long, secret_long
        
        try:
            # 获取交易所信息
            info = signed_get("/fapi/v1/exchangeInfo", key=key_long, secret=secret_long)
            if not info or "symbols" not in info:
                return _fail("exchangeInfo获取失败")

            available = set()
            try:
                for it in info.get('symbols', []) or []:
                    s = it.get('symbol')
                    if s:
                        available.add(str(s).upper())
            except Exception:
                available = set()

            if available and sym not in available:
                resolved = None
                # 常见千倍/万倍币对
                for prefix in ("1000", "10000", "1000000"):
                    cand = f"{prefix}{sym}"
                    if cand in available:
                        resolved = cand
                        break

                if not resolved:
                    try:
                        candidates = [s for s in available if s.endswith(sym)]
                        candidates.sort()
                        resolved = candidates[0] if candidates else None
                    except Exception:
                        resolved = None

                if resolved:
                    if self.logger:
                        try:
                            self.logger.log(f"🔁 【{sym}】交易对自动映射为: {resolved}")
                        except Exception:
                            pass
                    sym = resolved
                else:
                    return _fail(f"无效交易对: {sym}")
            
            step_size = 0.001
            max_leverage = 125
            
            for item in info["symbols"]:
                if item["symbol"] == sym:
                    for f in item["filters"]:
                        if f["filterType"] == "LOT_SIZE":
                            step_size = float(f["stepSize"])
                    break
            
            # 获取价格
            price = None
            if self.ws_manager:
                try:
                    if hasattr(self.ws_manager, 'get_mark_price'):
                        price = self.ws_manager.get_mark_price(sym)
                except Exception:
                    price = None
                if price is None:
                    price = self.ws_manager.get_price(sym)
            
            if not price or price <= 0:
                try:
                    session = SessionManager.get_direct_session()
                    url = "https://fapi.binance.com/fapi/v1/ticker/price"
                    resp = session.get(url, params={"symbol": sym}, timeout=10)
                    if resp.status_code == 200:
                        price_data = resp.json()
                    else:
                        try:
                            price_data = resp.json()
                        except Exception:
                            price_data = {"code": resp.status_code, "msg": (resp.text or '').strip()}
                    if isinstance(price_data, dict) and 'price' in price_data:
                        price = float(price_data['price'])
                    else:
                        return _fail(f"价格获取失败: {price_data}")
                except Exception as e:
                    return _fail(f"价格获取异常: {e}")
            
            want_lev = self.leverage

            # ===== 下单前：检查合约模式（只检查不强制修改，避免有仓位时报错） =====
            key_cfg, sec_cfg = key_long, secret_long
            
            # 检查现有持仓（如果有持仓，不能修改保证金模式）
            has_position = False
            try:
                pos_data = signed_get("/fapi/v2/positionRisk", {"symbol": sym}, key=key_cfg, secret=sec_cfg)
                if isinstance(pos_data, list):
                    for p in pos_data:
                        if isinstance(p, dict):
                            amt = float(p.get('positionAmt', 0) or 0)
                            if abs(amt) > 1e-12:
                                has_position = True
                                break
            except Exception:
                pass

            # 1) 双向持仓模式（对冲）
            try:
                dual = signed_get("/fapi/v1/positionSide/dual", {}, key=key_cfg, secret=sec_cfg)
                dual_on = None
                if isinstance(dual, dict):
                    dual_on = dual.get('dualSidePosition')
                
                if str(dual_on).lower() not in ('true', '1'):
                    if not has_position:
                        # 无持仓，尝试设置
                        r = fast_post("/fapi/v1/positionSide/dual", {"dualSidePosition": "true"}, key_cfg, sec_cfg)
                        if isinstance(r, dict) and isinstance(r.get('code'), int) and r.get('code') < 0:
                            return _fail(f"设置双向持仓失败: {r}")
                        if self.logger:
                            self.logger.log(f"✅ 【{sym}】已设置双向持仓模式")
                    else:
                        # 有持仓，只警告不修改
                        if self.logger:
                            self.logger.log(f"⚠️ 【{sym}】双向持仓模式未开启，但因有持仓无法修改，请手动设置")
                        return _fail(f"双向持仓模式未开启，且有持仓无法自动修改，请先在交易所手动开启双向持仓模式")
            except Exception as e:
                return _fail(f"检测双向持仓异常: {e}")

            # 2) 联合保证金模式（multi-asset margin）
            try:
                mam = signed_get("/fapi/v1/multiAssetsMargin", {}, key=key_cfg, secret=sec_cfg)
                mam_on = None
                if isinstance(mam, dict):
                    mam_on = mam.get('multiAssetsMargin')
                
                if str(mam_on).lower() not in ('true', '1'):
                    if not has_position:
                        # 无持仓，尝试设置
                        r = fast_post("/fapi/v1/multiAssetsMargin", {"multiAssetsMargin": "true"}, key_cfg, sec_cfg)
                        if isinstance(r, dict) and isinstance(r.get('code'), int) and r.get('code') < 0:
                            return _fail(f"设置联合保证金失败: {r}")
                        if self.logger:
                            self.logger.log(f"✅ 【{sym}】已设置联合保证金模式")
                    else:
                        # 有持仓，只警告
                        if self.logger:
                            self.logger.log(f"⚠️ 【{sym}】联合保证金模式未开启，但因有持仓无法修改")
                        # 联合保证金不是必须的，只警告不阻止
            except Exception as e:
                if self.logger:
                    self.logger.log(f"⚠️ 【{sym}】检测联合保证金异常: {e}")

            # 3) 全仓（CROSSED）
            try:
                r = fast_post("/fapi/v1/marginType", {"symbol": sym, "marginType": "CROSSED"}, key_cfg, sec_cfg)
                if isinstance(r, dict) and isinstance(r.get('code'), int) and r.get('code') < 0:
                    code_i = int(r.get('code'))
                    if code_i == -4046:
                        # 已经是全仓模式
                        pass
                    elif code_i == -4047:
                        # 有未成交委托，无法切换
                        return _fail(
                            f"设置全仓失败(存在未成交委托，无法切换保证金模式)。"
                            f"请先撤销该币种挂单/算法单后再锁仓: {r}"
                        )
                    else:
                        return _fail(f"设置全仓失败: {r}")
                else:
                    if self.logger:
                        self.logger.log(f"✅ 【{sym}】已设置全仓模式")
            except Exception as e:
                return _fail(f"设置全仓异常: {e}")

            # 4) 杠杆
            try:
                r = fast_post("/fapi/v1/leverage", {"symbol": sym, "leverage": want_lev}, key_cfg, sec_cfg)
                if isinstance(r, dict) and isinstance(r.get('code'), int) and r.get('code') < 0:
                    code_i = int(r.get('code') or 0)
                    if code_i == -4028:
                        # 杠杆未变化
                        pass
                    else:
                        return _fail(f"设置杠杆失败: {r}")
                else:
                    if self.logger:
                        self.logger.log(f"✅ 【{sym}】已设置杠杆: {want_lev}x")
            except Exception as e:
                return _fail(f"设置杠杆异常: {e}")

            # ===== 交易层硬防重复下单：只要已有仓位，坚决不再开仓 =====
            existing_pos = {}

            def _fetch_existing_positions() -> Dict[str, float]:
                out = {}
                try:
                    if is_circuit_open():
                        return out
                except Exception:
                    pass
                try:
                    data = signed_get("/fapi/v2/positionRisk", {"symbol": sym}, key=key_long, secret=secret_long)
                except Exception:
                    data = None
                if not isinstance(data, list):
                    return out
                for it in (data or []):
                    if not isinstance(it, dict):
                        continue
                    if str(it.get('symbol') or '').upper().strip() != sym:
                        continue
                    ps = str(it.get('positionSide') or '').upper().strip()
                    try:
                        amt = float(it.get('positionAmt', 0) or 0)
                    except Exception:
                        amt = 0.0
                    if abs(amt) <= 1e-12:
                        continue
                    if ps not in ('LONG', 'SHORT'):
                        ps = 'LONG' if amt > 0 else 'SHORT'
                    out[ps] = abs(float(amt))
                return out

            def _has_stop_loss(k: str, sec: str, ps_u: str) -> bool:
                try:
                    if is_circuit_open():
                        return True
                except Exception:
                    pass
                want_side = 'SELL' if ps_u == 'LONG' else 'BUY'
                # 1) openAlgoOrders
                try:
                    ao = signed_get("/fapi/v1/openAlgoOrders", {"symbol": sym}, key=k, secret=sec)
                except Exception:
                    ao = None
                if isinstance(ao, dict) and 'orders' in ao:
                    ao_list = ao.get('orders')
                else:
                    ao_list = ao
                if isinstance(ao_list, list):
                    for it in ao_list:
                        if not isinstance(it, dict):
                            continue
                        if str(it.get('symbol') or '').upper().strip() != sym:
                            continue
                        pos_side = str(it.get('positionSide') or '').upper().strip()
                        if pos_side not in (ps_u, 'BOTH', ''):
                            continue
                        t = str(it.get('orderType') or it.get('type') or it.get('algoType') or '').upper().strip()
                        if ('STOP' in t) and ('TRAIL' not in t) and ('TAKE_PROFIT' not in t):
                            side = str(it.get('side') or '').upper().strip()
                            if side and side != want_side:
                                continue
                            return True

                # 2) openOrders
                try:
                    oo = signed_get("/fapi/v1/openOrders", {"symbol": sym}, key=k, secret=sec)
                except Exception:
                    oo = None
                if isinstance(oo, list):
                    for it in oo:
                        if not isinstance(it, dict):
                            continue
                        if str(it.get('symbol') or '').upper().strip() != sym:
                            continue
                        pos_side = str(it.get('positionSide') or '').upper().strip()
                        if pos_side not in (ps_u, 'BOTH', ''):
                            continue
                        t = str(it.get('type') or '').upper().strip()
                        if ('STOP' in t) and ('TRAIL' not in t) and ('TAKE_PROFIT' not in t):
                            side = str(it.get('side') or '').upper().strip()
                            if side and side != want_side:
                                continue
                            return True
                return False
            
            def _ensure_stop_loss_for_existing(ps_u: str, qty: float):
                try:
                    if is_circuit_open():
                        return
                except Exception:
                    return
                k, sec = (key_long, secret_long) if ps_u == 'LONG' else (key_short, secret_short)
                try:
                    if _has_stop_loss(k, sec, ps_u):
                        return
                except Exception:
                    pass

                try:
                    sl_u = float(self.stop_loss_u) if self.stop_loss_u is not None else 1.0
                except Exception:
                    sl_u = 1.0
                if sl_u <= 0:
                    return
                try:
                    # 取最新价（尽量mark price）
                    p0 = None
                    if self.ws_manager is not None:
                        if hasattr(self.ws_manager, 'get_mark_price'):
                            p0 = self.ws_manager.get_mark_price(sym)
                        if p0 is None and hasattr(self.ws_manager, 'get_price'):
                            p0 = self.ws_manager.get_price(sym)
                    try:
                        p0 = float(p0 or 0)
                    except Exception:
                        p0 = 0.0
                    if p0 <= 0:
                        session = SessionManager.get_direct_session()
                        resp = session.get(
                            "https://fapi.binance.com/fapi/v1/ticker/price",
                            params={"symbol": sym},
                            timeout=10,
                        )
                        data = resp.json() if resp is not None else {}
                        p0 = float((data or {}).get('price') or 0)
                    if p0 <= 0:
                        return

                    delta = float(sl_u) / float(qty)
                    if ps_u == 'LONG':
                        stop_price = float(p0) - delta
                        order_side = 'SELL'
                    else:
                        stop_price = float(p0) + delta
                        order_side = 'BUY'
                    if ps_u == 'SHORT':
                        stop_price = PrecisionManager.adjust_price_ceil(float(stop_price), sym)
                    else:
                        stop_price = PrecisionManager.adjust_price_floor(float(stop_price), sym)

                    st = ClosingStrategy(k, sec, self.ws_manager, self.logger)
                    r = st.place_stop_loss(sym, order_side, float(qty), float(stop_price), ps_u)
                    if isinstance(r, dict) and (r.get('orderId') or r.get('algoId') or r.get('clientAlgoId')):
                        try:
                            self.signals.stop_loss_placed.emit(sym, ps_u, float(stop_price))
                        except Exception:
                            pass
                except Exception:
                    return

            existing_pos = _fetch_existing_positions()
            if isinstance(existing_pos, dict) and existing_pos:
                try:
                    self.logger.log(f"ℹ️ 【{sym}】检测到已有仓位，禁止重新下单，仅补漏止损: {existing_pos}")
                except Exception:
                    pass
                try:
                    for ps_u, qty in existing_pos.items():
                        try:
                            qv = float(qty or 0)
                        except Exception:
                            qv = 0.0
                        if qv > 1e-12:
                            _ensure_stop_loss_for_existing(str(ps_u).upper(), qv)
                except Exception:
                    pass

                # 一个币对完成后，等待一段时间再锁下一对
                try:
                    cd = float(self.pair_cooldown_sec or 0)
                except Exception:
                    cd = 0
                if cd > 0:
                    time.sleep(cd)
                return True

            bid0 = 0.0
            ask0 = 0.0
            try:
                session = SessionManager.get_direct_session()
                resp = session.get(
                    "https://fapi.binance.com/fapi/v1/ticker/bookTicker",
                    params={"symbol": sym},
                    timeout=10,
                )
                data = resp.json() if resp is not None else {}
                if isinstance(data, dict):
                    try:
                        bid0 = float(data.get('bidPrice') or 0)
                    except Exception:
                        bid0 = 0.0
                    try:
                        ask0 = float(data.get('askPrice') or 0)
                    except Exception:
                        ask0 = 0.0
            except Exception:
                bid0 = 0.0
                ask0 = 0.0

            ref_price = float(price or 0)
            try:
                if bid0 > 0 and ask0 > 0:
                    ref_price = (float(bid0) + float(ask0)) / 2.0
            except Exception:
                ref_price = float(price or 0)

            need_long = safe_float(self.need_long_qty, 0.0)
            need_short = safe_float(self.need_short_qty, 0.0)

            # 若未指定补齐数量，则按本金开双边
            if need_long <= 1e-12 and need_short <= 1e-12:
                p_for_qty = ref_price if (ref_price and ref_price > 0) else price
                raw_qty = self.capital * want_lev / float(p_for_qty)
                qty = math.floor(raw_qty / step_size) * step_size
                need_long = qty
                need_short = qty

            def _format_qty(q: float) -> str:
                q2 = math.floor(max(0.0, q) / step_size) * step_size
                return f"{q2:.10f}".rstrip("0").rstrip("."), q2

            long_qty_str, long_qty = _format_qty(need_long)
            short_qty_str, short_qty = _format_qty(need_short)

            if long_qty <= 1e-12 and short_qty <= 1e-12:
                return _fail("需要下单数量为0")

            def _check_min_margin(q: float) -> bool:
                try:
                    actual_u = q * price / want_lev
                    return actual_u >= 0.5
                except Exception:
                    return False

            if long_qty > 1e-12 and not _check_min_margin(long_qty):
                return _fail(f"下单金额过小: LONG qty={long_qty_str}")
            if short_qty > 1e-12 and not _check_min_margin(short_qty):
                return _fail(f"下单金额过小: SHORT qty={short_qty_str}")
            
            time.sleep(0.05)
            
            def _fetch_book_prices() -> Dict[str, float]:
                bid = None
                ask = None
                try:
                    session = SessionManager.get_direct_session()
                    resp = session.get(
                        "https://fapi.binance.com/fapi/v1/ticker/bookTicker",
                        params={"symbol": sym},
                        timeout=10,
                    )
                    data = resp.json() if resp is not None else {}
                    if isinstance(data, dict):
                        try:
                            bid = float(data.get('bidPrice') or 0)
                        except Exception:
                            bid = None
                        try:
                            ask = float(data.get('askPrice') or 0)
                        except Exception:
                            ask = None
                except Exception:
                    bid = None
                    ask = None

                if bid is None or bid <= 0 or ask is None or ask <= 0:
                    try:
                        p0 = None
                        if self.ws_manager is not None:
                            if hasattr(self.ws_manager, 'get_mark_price'):
                                p0 = self.ws_manager.get_mark_price(sym)
                            if p0 is None and hasattr(self.ws_manager, 'get_price'):
                                p0 = self.ws_manager.get_price(sym)
                        p0 = float(p0 or 0)
                    except Exception:
                        p0 = 0.0
                    if p0 > 0:
                        bid = float(p0)
                        ask = float(p0)

                out = {}
                if bid is not None:
                    out['bid'] = float(bid)
                if ask is not None:
                    out['ask'] = float(ask)
                return out

            def _format_price(p: float) -> str:
                try:
                    p2 = float(p or 0)
                except Exception:
                    p2 = 0.0
                return f"{p2:.12f}".rstrip('0').rstrip('.')

            def _place_batch_orders(k: str, sec: str, orders: List[Dict]) -> List[Dict]:
                """使用批量下单API，一次最多5个订单"""
                import json
                if not orders or len(orders) > 5:
                    return []
                try:
                    params = {"batchOrders": json.dumps(orders)}
                    result = fast_post("/fapi/v1/batchOrders", params, k, sec)
                    if isinstance(result, list):
                        return result
                    return []
                except Exception:
                    return []
            
            def _place_limit_gtc(k: str, sec: str, side: str, pos_side: str, qty_str: str, limit_price: float) -> Dict:
                """使用GTC限价单，享受Maker费率"""
                params = {
                    "symbol": sym,
                    "side": side,
                    "positionSide": pos_side,
                    "type": "LIMIT",
                    "timeInForce": "GTC",  # Good-Till-Cancel，有机会享受Maker费率
                    "quantity": qty_str,
                    "price": _format_price(limit_price),
                }
                r0 = fast_post("/fapi/v1/order", params, k, sec)
                return r0 or {}

            def _fetch_position_snapshot() -> Dict[str, Dict[str, float]]:
                out: Dict[str, Dict[str, float]] = {}

                def _merge_from(k: str, sec: str):
                    try:
                        data = signed_get("/fapi/v2/positionRisk", {"symbol": sym}, key=k, secret=sec)
                    except Exception:
                        data = None
                    if not isinstance(data, list):
                        return
                    for it in (data or []):
                        if not isinstance(it, dict):
                            continue
                        if str(it.get('symbol') or '').upper().strip() != sym:
                            continue
                        ps = str(it.get('positionSide') or '').upper().strip()
                        try:
                            amt = float(it.get('positionAmt', 0) or 0)
                        except Exception:
                            amt = 0.0
                        if abs(amt) <= 1e-12:
                            continue
                        if ps not in ('LONG', 'SHORT'):
                            ps = 'LONG' if amt > 0 else 'SHORT'
                        try:
                            entry = float(it.get('entryPrice', 0) or 0)
                        except Exception:
                            entry = 0.0
                        cur = out.get(ps) if isinstance(out, dict) else None
                        cur_qty = 0.0
                        try:
                            if isinstance(cur, dict):
                                cur_qty = float(cur.get('qty') or 0)
                        except Exception:
                            cur_qty = 0.0
                        new_qty = abs(float(amt))
                        if new_qty > cur_qty + 1e-12:
                            out[ps] = {
                                'qty': new_qty,
                                'entry': float(entry or 0.0),
                            }

                _merge_from(key_long, secret_long)
                try:
                    if key_short and secret_short and (key_short != key_long):
                        _merge_from(key_short, secret_short)
                except Exception:
                    pass
                return out

            def _wait_positions(want_sides: List[str], timeout_sec: float = 6.0, interval_sec: float = 0.25) -> Dict[str, Dict[str, float]]:
                t0 = time.time()
                last = {}
                while True:
                    last = _fetch_position_snapshot()
                    ok = True
                    for ps in want_sides:
                        if ps not in last:
                            ok = False
                            break
                    if ok:
                        return last
                    if time.time() - t0 >= float(timeout_sec or 0):
                        return last
                    time.sleep(float(interval_sec or 0.1))

            def _rollback_to_flat(pos_snapshot: Dict[str, Dict[str, float]]):
                try:
                    for ps_u in ('LONG', 'SHORT'):
                        snap = pos_snapshot.get(ps_u) if isinstance(pos_snapshot, dict) else None
                        qty = 0.0
                        try:
                            if isinstance(snap, dict):
                                qty = float(snap.get('qty') or 0)
                        except Exception:
                            qty = 0.0
                        if qty <= 1e-12:
                            continue

                        if ps_u == 'LONG':
                            side = 'SELL'
                            k, sec = key_long, secret_long
                        else:
                            side = 'BUY'
                            k, sec = key_short, secret_short

                        try:
                            st = ClosingStrategy(k, sec, self.ws_manager, self.logger)
                            _ = st.close_position_market(sym, side, float(qty), ps_u, reduce_only=True)
                        except Exception:
                            pass

                    # 等待回到空仓
                    t0 = time.time()
                    while time.time() - t0 < 6.0:
                        cur = _fetch_position_snapshot()
                        if not isinstance(cur, dict) or not cur:
                            break
                        time.sleep(0.25)
                except Exception:
                    return

            if bid0 <= 0 or ask0 <= 0:
                bp = _fetch_book_prices()
                try:
                    bid0 = float(bp.get('bid') or 0)
                except Exception:
                    bid0 = 0.0
                try:
                    ask0 = float(bp.get('ask') or 0)
                except Exception:
                    ask0 = 0.0
            if bid0 <= 0 or ask0 <= 0:
                return _fail("盘口价格获取失败")

            max_attempts = 3
            
            want_sides = []
            if long_qty > 1e-12:
                want_sides.append('LONG')
            if short_qty > 1e-12:
                want_sides.append('SHORT')

            last_err = None
            pos_snapshot = {}
            for attempt in range(max_attempts):
                if is_circuit_open():
                    return _fail(f"风控熔断中，停止锁仓: {get_circuit_reason()}")

                # 使用中间价作为参考价格，确保多空单价格一致
                mid_price = (float(bid0) + float(ask0)) / 2.0
                
                # GTC限价单策略：略高于/低于中间价，确保快速成交同时有机会享受Maker费率
                # 第一次尝试：激进挂单（0.02%偏移）
                # 后续尝试：逐步增加偏移
                premium_bps = 2.0 + float(attempt) * 4.0  # 2, 6, 10 bps
                premium = float(premium_bps) / 10000.0
                
                buy_price = float(mid_price) * (1.0 + premium)
                sell_price = float(mid_price) * (1.0 - premium)
                
                try:
                    buy_price = PrecisionManager.adjust_price_ceil(float(buy_price), sym)
                except Exception:
                    buy_price = float(buy_price)
                try:
                    sell_price = PrecisionManager.adjust_price_floor(float(sell_price), sym)
                except Exception:
                    sell_price = float(sell_price)

                # 使用批量下单API
                batch_orders = []
                if long_qty > 1e-12:
                    batch_orders.append({
                        "symbol": sym,
                        "side": "BUY",
                        "positionSide": "LONG",
                        "type": "LIMIT",
                        "timeInForce": "GTC",
                        "quantity": long_qty_str,
                        "price": _format_price(buy_price),
                    })
                if short_qty > 1e-12:
                    batch_orders.append({
                        "symbol": sym,
                        "side": "SELL",
                        "positionSide": "SHORT",
                        "type": "LIMIT",
                        "timeInForce": "GTC",
                        "quantity": short_qty_str,
                        "price": _format_price(sell_price),
                    })
                
                # 提交批量订单
                results_list = _place_batch_orders(key_long, secret_long, batch_orders)
                
                # 解析结果
                results = {}
                if len(results_list) >= len(batch_orders):
                    idx = 0
                    if long_qty > 1e-12:
                        results['LONG'] = results_list[idx]
                        idx += 1
                    if short_qty > 1e-12:
                        results['SHORT'] = results_list[idx]
                else:
                    # 批量下单失败，回退到单独下单
                    if long_qty > 1e-12:
                        results['LONG'] = _place_limit_gtc(key_long, secret_long, 'BUY', 'LONG', long_qty_str, buy_price)
                    if short_qty > 1e-12:
                        results['SHORT'] = _place_limit_gtc(key_short, secret_short, 'SELL', 'SHORT', short_qty_str, sell_price)

                buy_ok = True
                sell_ok = True
                long_order_id = None
                short_order_id = None
                
                if long_qty > 1e-12:
                    br = results.get('LONG')
                    buy_ok = bool(isinstance(br, dict) and br.get('orderId'))
                    if buy_ok:
                        long_order_id = br.get('orderId')
                if short_qty > 1e-12:
                    sr = results.get('SHORT')
                    sell_ok = bool(isinstance(sr, dict) and sr.get('orderId'))
                    if sell_ok:
                        short_order_id = sr.get('orderId')

                if (not buy_ok) or (not sell_ok):
                    last_err = f"下单返回失败: LONG={results.get('LONG')} SHORT={results.get('SHORT')}"
                    # 可能已开出单腿：查持仓后回滚
                    try:
                        pos_snapshot = _fetch_position_snapshot()
                        if pos_snapshot:
                            _rollback_to_flat(pos_snapshot)
                    except Exception:
                        pass
                    time.sleep(0.4)
                    continue

                # 等待GTC订单成交（最多5秒）
                wait_start = time.time()
                wait_timeout = 5.0
                all_filled = False
                
                while time.time() - wait_start < wait_timeout:
                    try:
                        # 检查订单状态
                        long_filled = True
                        short_filled = True
                        
                        if long_order_id:
                            order_status = signed_get("/fapi/v1/order", {
                                "symbol": sym,
                                "orderId": long_order_id
                            }, key=key_long, secret=secret_long)
                            if isinstance(order_status, dict):
                                status = order_status.get('status', '')
                                long_filled = (status == 'FILLED')
                        
                        if short_order_id:
                            order_status = signed_get("/fapi/v1/order", {
                                "symbol": sym,
                                "orderId": short_order_id
                            }, key=key_short, secret=secret_short)
                            if isinstance(order_status, dict):
                                status = order_status.get('status', '')
                                short_filled = (status == 'FILLED')
                        
                        if long_filled and short_filled:
                            all_filled = True
                            break
                        
                        time.sleep(0.2)
                    except Exception:
                        time.sleep(0.2)
                
                if all_filled:
                    # 订单已成交，检查持仓
                    pos_snapshot = _wait_positions(want_sides, timeout_sec=2.0)
                    if all([(ps in pos_snapshot) for ps in want_sides]):
                        # 检查数量
                        ok_qty = True
                        try:
                            if 'LONG' in pos_snapshot and long_qty > 1e-12:
                                ok_qty = ok_qty and (float(pos_snapshot.get('LONG', {}).get('qty') or 0) >= float(long_qty) * 0.98)
                            if 'SHORT' in pos_snapshot and short_qty > 1e-12:
                                ok_qty = ok_qty and (float(pos_snapshot.get('SHORT', {}).get('qty') or 0) >= float(short_qty) * 0.98)
                        except Exception:
                            ok_qty = False
                        
                        if ok_qty:
                            break
                
                # 未完全成交，撤单并重试
                try:
                    if long_order_id:
                        fast_post("/fapi/v1/order", {
                            "symbol": sym,
                            "orderId": long_order_id
                        }, key_long, secret_long, method="DELETE")
                    if short_order_id:
                        fast_post("/fapi/v1/order", {
                            "symbol": sym,
                            "orderId": short_order_id
                        }, key_short, secret_short, method="DELETE")
                except Exception:
                    pass
                
                # 检查是否有部分成交，如果有则回滚
                pos_snapshot = _fetch_position_snapshot()
                if pos_snapshot:
                    _rollback_to_flat(pos_snapshot)
                
                last_err = f"GTC订单未在{wait_timeout}秒内成交，撤单重试"
                time.sleep(0.4)
            else:
                return _fail(last_err or "锁仓失败(多次重试仍未形成双腿)")

            # 立即挂两腿止损（使用各自key，避免跨key权限/订单视角差异）

            try:
                sl_u = float(self.stop_loss_u) if self.stop_loss_u is not None else 1.0
            except Exception:
                sl_u = 1.0
            try:
                if sl_u > 0:
                    # pos_snapshot 已在开仓阶段对齐到双腿
                    if not isinstance(pos_snapshot, dict) or not pos_snapshot:
                        pos_snapshot = _wait_positions(want_sides)

                    def _place_sl(k: str, sec: str, ps: str, fallback_qty: float):
                        try:
                            snap = pos_snapshot.get(str(ps).upper()) if isinstance(pos_snapshot, dict) else None
                            qty = None
                            entry = None
                            try:
                                if isinstance(snap, dict):
                                    qty = float(snap.get('qty') or 0)
                                    entry = float(snap.get('entry') or 0)
                            except Exception:
                                qty = None
                                entry = None
                            if not qty or qty <= 1e-12:
                                qty = float(fallback_qty or 0)
                            if qty <= 1e-12:
                                return None

                            p0 = None
                            if entry and entry > 0:
                                p0 = entry
                            elif self.ws_manager is not None:
                                try:
                                    if hasattr(self.ws_manager, 'get_mark_price'):
                                        p0 = self.ws_manager.get_mark_price(sym)
                                    if p0 is None and hasattr(self.ws_manager, 'get_price'):
                                        p0 = self.ws_manager.get_price(sym)
                                except Exception:
                                    p0 = None
                            try:
                                p0 = float(p0 or 0)
                            except Exception:
                                p0 = 0.0
                            if p0 <= 0:
                                try:
                                    session = SessionManager.get_direct_session()
                                    resp = session.get(
                                        "https://fapi.binance.com/fapi/v1/ticker/price",
                                        params={"symbol": sym},
                                        timeout=10,
                                    )
                                    data = resp.json() if resp is not None else {}
                                    p0 = float((data or {}).get('price') or 0)
                                except Exception:
                                    p0 = 0.0
                            if p0 <= 0:
                                return None

                            delta = float(sl_u) / float(qty)
                            if str(ps).upper() == 'LONG':
                                stop_price = p0 - delta
                                order_side = 'SELL'
                            else:
                                stop_price = p0 + delta
                                order_side = 'BUY'

                            try:
                                if str(ps).upper() == 'SHORT':
                                    stop_price = PrecisionManager.adjust_price_ceil(float(stop_price), sym)
                                else:
                                    stop_price = PrecisionManager.adjust_price_floor(float(stop_price), sym)
                            except Exception:
                                stop_price = float(stop_price)

                            st = ClosingStrategy(k, sec, self.ws_manager, self.logger)
                            r = st.place_stop_loss(sym, order_side, float(qty), float(stop_price), str(ps).upper())
                            if isinstance(r, dict) and (r.get('orderId') or r.get('algoId') or r.get('clientAlgoId')):
                                try:
                                    self.signals.stop_loss_placed.emit(sym, str(ps).upper(), float(stop_price))
                                except Exception:
                                    pass
                            return r
                        except Exception:
                            return None

                    with ThreadPoolExecutor(max_workers=2) as ex:
                        sl_futs = []
                        if long_qty > 1e-12:
                            sl_futs.append(ex.submit(_place_sl, key_long, secret_long, 'LONG', long_qty))
                        if short_qty > 1e-12:
                            sl_futs.append(ex.submit(_place_sl, key_short, secret_short, 'SHORT', short_qty))
                        for f in sl_futs:
                            try:
                                _ = f.result(timeout=25)
                            except Exception:
                                pass
            except Exception:
                pass
            
            if self.logger:
                self.logger.log(f"✅ 【{sym}】锁仓完成")

            # 一个币对完成后，等待一段时间再锁下一对（满足币安下单节奏/风控）
            try:
                cd = float(self.pair_cooldown_sec or 0)
            except Exception:
                cd = 0
            if cd > 0:
                time.sleep(cd)
            
            return True
            
        except Exception as e:
            if self.logger:
                self.logger.log(f"❌ 【{sym}】锁仓异常: {e}")
            try:
                self._last_error = str(e)
            except Exception:
                pass
            return False


class LockManager(QObject):
    """锁仓管理器"""
    
    # 信号
    all_tasks_finished = pyqtSignal()
    progress_updated = pyqtSignal(int, int)  # 完成数, 总数
    stop_loss_placed = pyqtSignal(str, str, float)  # symbol, position_side, stop_price
    
    def __init__(self, api_manager, ws_manager=None, logger=None):
        super().__init__()
        self.api_manager = api_manager
        self.ws_manager = ws_manager
        self.logger = logger
        self.thread_pool = QThreadPool()
        self.thread_pool.setMaxThreadCount(1)  # 限制并发数（避免触发币安风控封IP）
        
        self._completed_count = 0
        self._total_count = 0
        self._success_list = []
        self._failed_list = []
    
    def start_lock_batch(self, symbols: List[str], leverage: int, capital: float, lock_specs: Optional[Dict[str, Dict]] = None,
                        stop_loss_u: float = 1.0, pair_cooldown_sec: float = 2.0):
        """
        批量锁仓
        
        Args:
            symbols: 币种列表
            leverage: 杠杆倍数
            capital: 单个币种本金(U)
        """
        self._completed_count = 0
        self._total_count = len(symbols)
        self._success_list = []
        self._failed_list = []
        
        for i, symbol in enumerate(symbols):
            spec = (lock_specs or {}).get(symbol, {}) if isinstance(lock_specs, dict) else {}
            need_long_qty = safe_float(spec.get('need_long_qty', 0.0)) if isinstance(spec, dict) else 0.0
            need_short_qty = safe_float(spec.get('need_short_qty', 0.0)) if isinstance(spec, dict) else 0.0
            try:
                sl_u = float(stop_loss_u) if stop_loss_u is not None else 1.0
            except Exception:
                sl_u = 1.0
            task = LockTask(
                symbol=symbol,
                api_manager=self.api_manager,
                ws_manager=self.ws_manager,
                leverage=leverage,
                capital=capital,
                logger=self.logger,
                task_id=i,
                total_tasks=len(symbols),
                need_long_qty=need_long_qty,
                need_short_qty=need_short_qty,
                stop_loss_u=sl_u,
                pair_cooldown_sec=float(pair_cooldown_sec or 2.0),
            )
            
            task.signals.finished.connect(self._on_task_finished)
            task.signals.success.connect(self._on_task_success)
            task.signals.failed.connect(self._on_task_failed)
            try:
                task.signals.stop_loss_placed.connect(self.stop_loss_placed.emit)
            except Exception:
                pass
            
            self.thread_pool.start(task)
    
    def _on_task_finished(self):
        """任务完成回调"""
        self._completed_count += 1
        self.progress_updated.emit(self._completed_count, self._total_count)
        
        if self._completed_count >= self._total_count:
            self.all_tasks_finished.emit()
    
    def _on_task_success(self, symbol: str):
        """任务成功回调"""
        self._success_list.append(symbol)
    
    def _on_task_failed(self, symbol: str, error: str):
        """任务失败回调"""
        self._failed_list.append((symbol, error))
    
    def get_results(self) -> Dict:
        """获取执行结果"""
        return {
            "total": self._total_count,
            "completed": self._completed_count,
            "success": self._success_list,
            "failed": self._failed_list
        }
    
    def is_running(self) -> bool:
        """检查是否正在运行"""
        return self._completed_count < self._total_count
