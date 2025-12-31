# -*- coding: utf-8 -*-
"""
WebSocket管理器 - 管理Binance WebSocket连接
"""

import json
import threading
import time
import uuid
from typing import Dict, Optional
import websocket
from PyQt5.QtCore import QObject, pyqtSignal

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.signed_requests import create_listen_key, keepalive_listen_key, build_ws_api_signed_params


class WebSocketSignals(QObject):
    """WebSocket信号"""
    connected = pyqtSignal()
    disconnected = pyqtSignal()
    error = pyqtSignal(str)
    price_updated = pyqtSignal(str, float)  # symbol, price
    positions_updated = pyqtSignal(dict)  # positions_by_symbol
    order_trade_updated = pyqtSignal(dict)  # raw ORDER_TRADE_UPDATE payload


class WebSocketManager:
    """WebSocket管理器 - 管理市场数据流"""

    DEFAULT_MARK_PRICE_STREAMS_URL = (
        "wss://fstream.binance.com/stream?streams=!markPrice@arr@1s"
    )

    USER_STREAM_BASE_URL = "wss://fstream.binance.com/ws/"
    WS_API_URL = "wss://ws-fapi.binance.com/ws-fapi/v1"
    
    def __init__(self):
        self.ws: Optional[websocket.WebSocketApp] = None
        self.user_ws: Optional[websocket.WebSocketApp] = None
        self.api_ws: Optional[websocket.WebSocketApp] = None
        self.price_data: Dict[str, Dict] = {}
        self.position_data: Dict[str, Dict] = {}
        self.connected = False
        self.lock = threading.Lock()
        self.signals = WebSocketSignals()
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._reconnect_count = 0
        # 市场WS偶发 EOF/断连很常见：不要轻易因为重连次数而永久停掉
        self._max_reconnect = 10 ** 9

        self._market_stream_url = self.DEFAULT_MARK_PRICE_STREAMS_URL

        self._user_running = False
        self._user_thread: Optional[threading.Thread] = None
        self._listen_key = ""
        self._listen_key_api_key = ""
        self._listen_key_keepalive_ts = 0

        self._api_running = False
        self._api_thread: Optional[threading.Thread] = None
        self._api_connected = False
        self._api_lock = threading.Lock()
        self._api_pending: Dict[str, Dict] = {}
    
    def connect_market_stream(self, stream_url: str = None):
        """连接市场数据流"""
        if self._running:
            return

        if stream_url:
            self._market_stream_url = stream_url
        
        self._running = True
        self._thread = threading.Thread(target=self._run_websocket, daemon=True)
        self._thread.start()
    
    def _run_websocket(self):
        """运行WebSocket连接"""
        while self._running and self._reconnect_count < self._max_reconnect:
            try:
                self.ws = websocket.WebSocketApp(
                    self._market_stream_url,
                    on_open=self._on_open,
                    on_message=self._on_message,
                    on_error=self._on_error,
                    on_close=self._on_close,
                )
                self.ws.run_forever(ping_interval=30, ping_timeout=10)
            except Exception as e:
                print(f"WebSocket连接异常: {e}")

            # run_forever 返回意味着连接已结束；若仍在运行则做退避重连
            if not self._running:
                break
            try:
                self._reconnect_count += 1
            except Exception:
                self._reconnect_count = 1
            try:
                backoff = min(60, 2 ** max(0, self._reconnect_count - 1))
            except Exception:
                backoff = 5
            time.sleep(backoff)

        if self._reconnect_count >= self._max_reconnect:
            print("WebSocket重连次数超限")
    
    def _on_open(self, ws):
        """连接打开回调"""
        self.connected = True
        self._reconnect_count = 0
        self.signals.connected.emit()
        print("WebSocket市场数据流连接成功")
    
    def _on_message(self, ws, message):
        """消息接收回调"""
        try:
            data = json.loads(message)
            
            if isinstance(data, list):
                # 标记价格数组
                for item in data:
                    if isinstance(item, dict) and 's' in item:
                        symbol = item['s']
                        mark_price = float(item.get('p', 0))
                        
                        with self.lock:
                            self.price_data[symbol] = {
                                'mark_price': mark_price,
                                'index_price': float(item.get('i', 0)),
                                'estimated_price': float(item.get('P', 0)),
                                'funding_rate': float(item.get('r', 0)),
                                'next_funding_time': item.get('T', 0),
                                'update_time': time.time()
                            }
                        
                        self.signals.price_updated.emit(symbol, mark_price)
                        
            elif 'stream' in data:
                if 'data' not in data:
                    return

                payload = data['data']
                if isinstance(payload, list):
                    for item in payload:
                        if isinstance(item, dict):
                            self._handle_mark_price_item(item)
                elif isinstance(payload, dict):
                    self._handle_mark_price_item(payload)
                            
        except Exception as e:
            try:
                now = time.time()
                last_ts = float(getattr(self, '_last_market_parse_err_ts', 0) or 0)
                if now - last_ts > 5:
                    setattr(self, '_last_market_parse_err_ts', now)
                    self.signals.error.emit(f"market stream parse error: {e}")
            except Exception:
                pass

    def _handle_mark_price_item(self, item: Dict):
        if 's' in item:
            symbol = str(item.get('s', '')).upper()
        elif 'symbol' in item:
            symbol = str(item.get('symbol', '')).upper()
        else:
            return

        if not symbol:
            return

        mark_price = float(item.get('p', item.get('markPrice', 0)) or 0)
        if mark_price <= 0:
            return

        with self.lock:
            self.price_data[symbol] = {
                'mark_price': mark_price,
                'index_price': float(item.get('i', 0) or 0),
                'estimated_price': float(item.get('P', 0) or 0),
                'funding_rate': float(item.get('r', 0) or 0),
                'next_funding_time': item.get('T', 0),
                'update_time': time.time()
            }

        self.signals.price_updated.emit(symbol, mark_price)
    
    def _on_error(self, ws, error):
        """错误回调"""
        self.signals.error.emit(str(error))
        print(f"WebSocket错误: {error}")
    
    def _on_close(self, ws, close_status_code, close_msg):
        """连接关闭回调"""
        self.connected = False
        self.signals.disconnected.emit()
        print(f"WebSocket连接关闭: {close_status_code} - {close_msg}")
        # 自动重连由 _run_websocket 主循环统一处理（避免重复计数/重复sleep）
    
    def get_price(self, symbol: str) -> Optional[float]:
        """获取指定交易对的标记价格"""
        with self.lock:
            if symbol in self.price_data:
                return self.price_data[symbol].get('mark_price')
        return None
    
    def get_price_data(self, symbol: str) -> Optional[Dict]:
        """获取指定交易对的完整价格数据"""
        with self.lock:
            return self.price_data.get(symbol)
    
    def get_all_prices(self) -> Dict[str, float]:
        """获取所有交易对的价格"""
        with self.lock:
            return {s: d.get('mark_price', 0) for s, d in self.price_data.items()}
    
    def is_connected(self) -> bool:
        """检查WebSocket连接状态"""
        return self.connected
    
    def disconnect(self):
        """断开WebSocket连接"""
        self._running = False
        if self.ws:
            self.ws.close()
            self.ws = None
        self.connected = False

        self.disconnect_user_stream()
        self.disconnect_ws_api()
    
    def reconnect(self):
        """重新连接"""
        self.disconnect()
        time.sleep(1)
        self._reconnect_count = 0
        self.connect_market_stream()

    def connect_user_stream(self, api_key: str):
        if self._user_running:
            return
        if not api_key:
            return

        self._listen_key_api_key = api_key
        self._listen_key = create_listen_key(api_key)
        if not self._listen_key:
            return

        self._user_running = True
        self._user_thread = threading.Thread(target=self._run_user_stream, daemon=True)
        self._user_thread.start()

    def _run_user_stream(self):
        reconnect_count = 0
        max_reconnect = 10

        while self._user_running and reconnect_count < max_reconnect:
            try:
                url = f"{self.USER_STREAM_BASE_URL}{self._listen_key}"
                self.user_ws = websocket.WebSocketApp(
                    url,
                    on_open=self._on_user_open,
                    on_message=self._on_user_message,
                    on_error=self._on_user_error,
                    on_close=self._on_user_close,
                )
                self.user_ws.run_forever(ping_interval=30, ping_timeout=10)

            except Exception:
                reconnect_count += 1
                time.sleep(3)

            if not self._user_running:
                break

            if reconnect_count < max_reconnect:
                self._listen_key = create_listen_key(self._listen_key_api_key)
                if not self._listen_key:
                    break

        self._user_running = False

    def _on_user_open(self, ws):
        self._listen_key_keepalive_ts = time.time()

    def _on_user_message(self, ws, message):
        try:
            data = json.loads(message)
            event_type = data.get('e')
            if event_type == 'ACCOUNT_UPDATE':
                account = data.get('a') or {}
                positions = account.get('P') or []
                if not isinstance(positions, list):
                    return

                # Binance Web UI 通常会过滤极小仓位；WS 也可能出现接近0但非0的残留。
                # 这里提高一点阈值，避免“左侧持仓数量比网页多1”的错觉。
                POS_EPS = 1e-6

                # 注意：ACCOUNT_UPDATE 的 P 很可能是“增量变更”，不是全量持仓快照。
                # 不能直接覆盖 self.position_data，否则 UI 可能只剩一个币，
                # 自动下单也会误判为“无仓”而重复下单。
                # positions_update[symbol] = {'long': position_data or None or <missing>, 'short': ...}
                # 这里我们用 dict 的 key 是否存在来表示“该方向是否在本次增量里出现”。
                positions_update: Dict[str, Dict] = {}
                for p in positions:
                    try:
                        symbol = str(p.get('s', '')).upper()
                        if not symbol:
                            continue

                        amt = float(p.get('pa', 0) or 0)

                        entry_price = float(p.get('ep', 0) or 0)
                        mark_price = self.get_price(symbol) or float(p.get('mp', 0) or 0)
                        unrealized_profit = float(p.get('up', 0) or 0)

                        ps = str(p.get('ps', '') or '').upper()
                        if ps in ('LONG', 'SHORT'):
                            position_side = ps
                            amount = abs(amt)
                        else:
                            if amt > 0:
                                position_side = 'LONG'
                                amount = amt
                            else:
                                position_side = 'SHORT'
                                amount = abs(amt)

                        if symbol not in positions_update:
                            positions_update[symbol] = {}

                        # amt == 0（或极小）：表示该方向仓位被清空，需要把缓存里的对应方向置空
                        if abs(amt) < POS_EPS:
                            if position_side == 'LONG':
                                positions_update[symbol]['long'] = None
                            else:
                                positions_update[symbol]['short'] = None
                            continue

                        position_data = {
                            'symbol': symbol,
                            'amount': amount,
                            'entry_price': entry_price,
                            'mark_price': mark_price,
                            'pnl': unrealized_profit,
                            'position_side': position_side,
                        }

                        # 保留旧缓存里的动态字段（止损/跟踪/止盈/杠杆/强平价等），避免被WS增量覆盖清空。
                        try:
                            with self.lock:
                                base_sym = self.position_data.get(symbol) if isinstance(self.position_data, dict) else None
                            base_side = None
                            if isinstance(base_sym, dict):
                                if position_side == 'LONG':
                                    base_side = base_sym.get('long')
                                else:
                                    base_side = base_sym.get('short')
                            if isinstance(base_side, dict) and base_side:
                                merged_side = dict(base_side)
                                merged_side.update(position_data)
                                position_data = merged_side
                        except Exception:
                            pass

                        if position_side == 'LONG':
                            positions_update[symbol]['long'] = position_data
                        else:
                            positions_update[symbol]['short'] = position_data

                    except Exception:
                        continue

                merged: Dict[str, Dict] = {}
                with self.lock:
                    base = self.position_data.copy() if isinstance(self.position_data, dict) else {}
                    merged = base

                    for sym, upd_sides in positions_update.items():
                        if sym not in merged or not isinstance(merged.get(sym), dict):
                            merged[sym] = {'long': None, 'short': None}

                        # 仅对本次增量里出现的方向做覆盖（None 也表示清空）
                        if 'long' in upd_sides:
                            merged[sym]['long'] = upd_sides.get('long')
                        if 'short' in upd_sides:
                            merged[sym]['short'] = upd_sides.get('short')

                        # 两边都为空则删除该symbol
                        try:
                            if not merged[sym].get('long') and not merged[sym].get('short'):
                                merged.pop(sym, None)
                        except Exception:
                            pass

                    self.position_data = merged

                self.signals.positions_updated.emit(merged)

            elif event_type == 'ORDER_TRADE_UPDATE':
                try:
                    if isinstance(data, dict):
                        self.signals.order_trade_updated.emit(dict(data))
                except Exception:
                    pass

            now = time.time()
            if self._listen_key_api_key and now - self._listen_key_keepalive_ts > 25 * 60:
                keepalive_listen_key(self._listen_key_api_key, self._listen_key)
                self._listen_key_keepalive_ts = now

        except Exception:
            return

    def _on_user_error(self, ws, error):
        self.signals.error.emit(str(error))

    def _on_user_close(self, ws, close_status_code, close_msg):
        if self._user_running:
            time.sleep(1)

    def disconnect_user_stream(self):
        self._user_running = False
        if self.user_ws:
            try:
                self.user_ws.close()
            except Exception:
                pass
            self.user_ws = None

    def get_positions_by_symbol(self) -> Dict[str, Dict]:
        with self.lock:
            return self.position_data.copy() if isinstance(self.position_data, dict) else {}

    def connect_ws_api(self):
        if self._api_running:
            return

        self._api_running = True
        self._api_thread = threading.Thread(target=self._run_ws_api, daemon=True)
        self._api_thread.start()

    def _run_ws_api(self):
        reconnect_count = 0
        max_reconnect = 5

        while self._api_running and reconnect_count < max_reconnect:
            try:
                self.api_ws = websocket.WebSocketApp(
                    self.WS_API_URL,
                    on_open=self._on_api_open,
                    on_message=self._on_api_message,
                    on_error=self._on_api_error,
                    on_close=self._on_api_close,
                )
                self.api_ws.run_forever(ping_interval=30, ping_timeout=10)
            except Exception:
                reconnect_count += 1
                time.sleep(2)

        self._api_running = False
        self._api_connected = False

    def _on_api_open(self, ws):
        self._api_connected = True

    def _on_api_message(self, ws, message):
        try:
            data = json.loads(message)
            req_id = str(data.get('id', ''))
            if not req_id:
                return

            with self._api_lock:
                pending = self._api_pending.get(req_id)
                if not pending:
                    return
                pending['response'] = data
                pending['event'].set()
        except Exception:
            return

    def _on_api_error(self, ws, error):
        self._api_connected = False
        self.signals.error.emit(str(error))

    def _on_api_close(self, ws, close_status_code, close_msg):
        self._api_connected = False
        if self._api_running:
            time.sleep(1)

    def disconnect_ws_api(self):
        self._api_running = False
        if self.api_ws:
            try:
                self.api_ws.close()
            except Exception:
                pass
            self.api_ws = None
        self._api_connected = False

    def ws_api_request(self, method: str, params: Dict, api_key: str, api_secret: str,
                       timeout: float = 5.0) -> Dict:
        if not method:
            return {"code": -1, "msg": "method empty"}

        if not self._api_running:
            self.connect_ws_api()

        start_ts = time.time()
        while not self._api_connected and time.time() - start_ts < 3:
            time.sleep(0.05)

        if not self._api_connected or not self.api_ws:
            return {"code": -1, "msg": "ws api not connected"}

        req_id = str(uuid.uuid4())
        signed_params = build_ws_api_signed_params(params, api_key, api_secret)
        if not signed_params:
            return {"code": -1, "msg": "sign params failed"}

        payload = {
            "id": req_id,
            "method": method,
            "params": signed_params,
        }

        ev = threading.Event()
        with self._api_lock:
            self._api_pending[req_id] = {"event": ev, "response": None}

        try:
            self.api_ws.send(json.dumps(payload))
        except Exception as e:
            with self._api_lock:
                self._api_pending.pop(req_id, None)
            return {"code": -1, "msg": str(e)}

        ok = ev.wait(timeout=timeout)
        with self._api_lock:
            pending = self._api_pending.pop(req_id, None)

        if not ok or not pending or not pending.get('response'):
            return {"code": -1, "msg": "ws api timeout"}

        resp = pending['response']
        if isinstance(resp, dict) and 'error' in resp and resp['error']:
            return {"code": -1, "msg": str(resp['error'])}

        return resp

    def place_market_order_ws(self, api_key: str, api_secret: str, symbol: str, side: str,
                              quantity: str, position_side: str = None) -> Dict:
        params = {
            "symbol": symbol,
            "side": side,
            "type": "MARKET",
            "quantity": quantity,
        }
        if position_side:
            params["positionSide"] = position_side

        resp = self.ws_api_request("order.place", params, api_key, api_secret)
        if not isinstance(resp, dict):
            return {"code": -1, "msg": "ws api invalid response"}

        status = resp.get('status')
        if status is not None and int(status) != 200:
            return {"code": -1, "msg": str(resp.get('error') or resp)}

        if 'result' in resp and isinstance(resp['result'], dict):
            return resp['result']

        return resp
