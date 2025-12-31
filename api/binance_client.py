# -*- coding: utf-8 -*-
"""
Binance客户端 - 封装常用API操作
"""

from typing import Dict, List, Optional, Tuple
import time
from .signed_requests import signed_get, signed_post, signed_delete, fast_post
try:
    from .signed_requests import public_get
except Exception:
    public_get = None


class BinanceClient:
    """Binance期货API客户端"""
    
    def __init__(self, api_key: str, api_secret: str):
        self.api_key = api_key
        self.api_secret = api_secret
    
    def get_account_info(self) -> Dict:
        """获取账户信息"""
        return signed_get("/fapi/v2/account", key=self.api_key, secret=self.api_secret)
    
    def get_balance(self) -> Dict:
        """获取USDT余额"""
        account_info = self.get_account_info()
        if not account_info:
            return {}
        
        for asset in account_info.get('assets', []):
            if asset.get('asset') == 'USDT':
                return {
                    'total': float(asset.get('walletBalance', 0)),
                    'available': float(asset.get('availableBalance', 0)),
                    'unrealized': float(asset.get('unrealizedProfit', 0)),
                    'margin_balance': float(asset.get('marginBalance', 0)),
                    'max_withdraw': float(asset.get('maxWithdrawAmount', 0))
                }
        return {}
    
    def get_positions(self) -> List[Dict]:
        """获取所有持仓"""
        result = signed_get("/fapi/v2/positionRisk", key=self.api_key, secret=self.api_secret)
        if not isinstance(result, list):
            return []
        
        # 过滤出有持仓的
        positions = []
        for p in result:
            amount = float(p.get('positionAmt', 0))
            if abs(amount) > 1e-8:
                positions.append({
                    'symbol': p.get('symbol', ''),
                    'amount': amount,
                    'entry_price': float(p.get('entryPrice', 0)),
                    'mark_price': float(p.get('markPrice', 0)),
                    'pnl': float(p.get('unRealizedProfit', 0)),
                    'leverage': int(p.get('leverage', 1)),
                    'margin_type': p.get('marginType', ''),
                    'position_side': 'LONG' if amount > 0 else 'SHORT',
                    'liquidation_price': float(p.get('liquidationPrice', 0))
                })
        
        return positions
    
    def get_positions_by_symbol(self) -> Dict[str, Dict]:
        """获取按币种分组的持仓"""
        positions = self.get_positions()
        positions_by_symbol = {}
        
        for pos in positions:
            symbol = pos['symbol']
            if symbol not in positions_by_symbol:
                positions_by_symbol[symbol] = {'long': None, 'short': None}
            
            if pos['position_side'] == 'LONG':
                positions_by_symbol[symbol]['long'] = pos
            else:
                positions_by_symbol[symbol]['short'] = pos
        
        return positions_by_symbol
    
    def get_exchange_info(self, symbol: str = None) -> Dict:
        """获取交易所信息"""
        params = {}
        if symbol:
            params['symbol'] = symbol
        return signed_get("/fapi/v1/exchangeInfo", params, self.api_key, self.api_secret)

    def get_24hr_tickers(self) -> List[Dict]:
        try:
            if public_get is not None:
                data = public_get("/fapi/v1/ticker/24hr", {}, timeout=15)
            else:
                from core.session_manager import SessionManager
                session = SessionManager.get_direct_session()
                url = "https://fapi.binance.com/fapi/v1/ticker/24hr"
                resp = session.get(url, timeout=15)
                data = resp.json() if resp.ok else []
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def get_leverage_brackets(self) -> Dict[str, int]:
        try:
            data = signed_get("/fapi/v1/leverageBracket", key=self.api_key, secret=self.api_secret)
            if not isinstance(data, list):
                return {}
            out: Dict[str, int] = {}
            for it in data:
                if not isinstance(it, dict):
                    continue
                sym = str(it.get('symbol', '')).upper()
                if not sym:
                    continue
                brackets = it.get('brackets')
                max_lev = 0
                if isinstance(brackets, list):
                    for b in brackets:
                        if not isinstance(b, dict):
                            continue
                        try:
                            lev = int(float(b.get('initialLeverage', 0) or 0))
                        except Exception:
                            lev = 0
                        if lev > max_lev:
                            max_lev = lev
                if max_lev > 0:
                    out[sym] = max_lev
            return out
        except Exception:
            return {}

    def get_marketcap_leverage_volume_futures_symbols(self, limit: int = 50, min_leverage: int = 75, *, top_marketcap: int = 200, min_volume: float = 10_000_000.0) -> List[str]:
        try:
            limit = int(limit or 50)
            limit = max(1, min(200, limit))
        except Exception:
            limit = 50

        try:
            min_leverage = int(min_leverage or 75)
            min_leverage = max(1, min(125, min_leverage))
        except Exception:
            min_leverage = 75

        try:
            top_marketcap = int(top_marketcap or 200)
            top_marketcap = max(1, min(250, top_marketcap))
        except Exception:
            top_marketcap = 200

        try:
            min_volume = float(min_volume or 0)
        except Exception:
            min_volume = 0.0

        exchange_info = self.get_exchange_info()
        eligible: Dict[str, str] = {}
        now_ms = int(time.time() * 1000)
        delist_horizon_ms = 30 * 24 * 60 * 60 * 1000
        if isinstance(exchange_info, dict):
            for s in exchange_info.get('symbols', []) or []:
                if not isinstance(s, dict):
                    continue
                sym = str(s.get('symbol', '')).upper().strip()
                if not sym:
                    continue
                if str(s.get('status', '')).upper() != 'TRADING':
                    continue
                if str(s.get('contractType', '')).upper() != 'PERPETUAL':
                    continue
                if str(s.get('quoteAsset', '')).upper() != 'USDT':
                    continue
                try:
                    delivery_date = int(s.get('deliveryDate', 0) or 0)
                except Exception:
                    delivery_date = 0
                if delivery_date and delivery_date < (now_ms + delist_horizon_ms):
                    continue
                base = str(s.get('baseAsset', '')).upper().strip()
                if not base:
                    continue
                if base.startswith('1000'):
                    base = base[4:]
                elif base.startswith('10000'):
                    base = base[5:]
                elif base.startswith('100000'):
                    base = base[6:]
                elif base.startswith('1000000'):
                    base = base[7:]
                elif base.startswith('10000000'):
                    base = base[8:]
                eligible[sym] = base

        if not eligible:
            return []

        max_leverages = self.get_leverage_brackets()
        if not isinstance(max_leverages, dict) or not max_leverages:
            return []

        eligible_syms = [s for s in eligible.keys() if int(max_leverages.get(s, 0) or 0) >= min_leverage]
        if not eligible_syms:
            return []

        tickers = self.get_24hr_tickers()
        vol_map: Dict[str, float] = {}
        if isinstance(tickers, list):
            for t in tickers:
                if not isinstance(t, dict):
                    continue
                sym = str(t.get('symbol', '')).upper().strip()
                if sym not in eligible:
                    continue
                v = None
                try:
                    v = float(t.get('volume', 0) or 0)
                except Exception:
                    v = 0.0
                vol_map[sym] = float(v)

        if min_volume > 0:
            eligible_syms = [s for s in eligible_syms if float(vol_map.get(s, 0) or 0) >= float(min_volume)]
        if not eligible_syms:
            return []

        mcap_set: set = set()
        try:
            from core.session_manager import SessionManager
            session = SessionManager.get_direct_session()
            url = "https://api.coingecko.com/api/v3/coins/markets"
            params = {
                "vs_currency": "usd",
                "order": "market_cap_desc",
                "per_page": int(top_marketcap),
                "page": 1,
                "sparkline": "false",
            }
            resp = session.get(url, params=params, timeout=15)
            data = resp.json() if resp.ok else None
            if isinstance(data, list):
                for it in data:
                    if not isinstance(it, dict):
                        continue
                    s = str(it.get('symbol', '')).upper().strip()
                    if s:
                        mcap_set.add(s)
        except Exception:
            mcap_set = set()

        if mcap_set:
            eligible_syms = [s for s in eligible_syms if eligible.get(s) in mcap_set]
        if not eligible_syms:
            return []

        ranked = [(float(vol_map.get(s, 0) or 0), s) for s in eligible_syms]
        ranked.sort(key=lambda x: x[0], reverse=True)
        out: List[str] = []
        for _v, s in ranked:
            out.append(s)
            if len(out) >= limit:
                break
        return out

    def get_top_volatile_futures_symbols(self, limit: int = 100, min_leverage: int = 75) -> List[str]:
        try:
            limit = int(limit or 100)
            limit = max(1, min(100, limit))
        except Exception:
            limit = 100

        try:
            min_leverage = int(min_leverage or 1)
            min_leverage = max(1, min(125, min_leverage))
        except Exception:
            min_leverage = 75

        exchange_info = self.get_exchange_info()
        symbols_info: Dict[str, Dict] = {}
        eligible: set = set()
        now_ms = int(time.time() * 1000)
        delist_horizon_ms = 30 * 24 * 60 * 60 * 1000
        if isinstance(exchange_info, dict):
            for s in exchange_info.get('symbols', []) or []:
                if not isinstance(s, dict):
                    continue
                sym = str(s.get('symbol', '')).upper()
                if not sym:
                    continue
                symbols_info[sym] = s
                if str(s.get('status', '')).upper() != 'TRADING':
                    continue
                if str(s.get('contractType', '')).upper() != 'PERPETUAL':
                    continue
                if str(s.get('quoteAsset', '')).upper() != 'USDT':
                    continue

                try:
                    delivery_date = int(s.get('deliveryDate', 0) or 0)
                except Exception:
                    delivery_date = 0
                if delivery_date and delivery_date < (now_ms + delist_horizon_ms):
                    continue
                eligible.add(sym)

        if not eligible:
            return []

        max_leverages = self.get_leverage_brackets()
        if not max_leverages:
            return []
        eligible = {s for s in eligible if int(max_leverages.get(s, 0) or 0) >= min_leverage}

        if not eligible:
            return []

        tickers = self.get_24hr_tickers()
        ranked = []
        for t in tickers:
            if not isinstance(t, dict):
                continue
            sym = str(t.get('symbol', '')).upper()
            if sym not in eligible:
                continue
            try:
                pct = float(t.get('priceChangePercent', 0) or 0)
            except Exception:
                pct = 0.0
            ranked.append((abs(pct), sym))

        ranked.sort(key=lambda x: x[0], reverse=True)
        out: List[str] = []
        for _score, sym in ranked:
            if sym not in symbols_info:
                continue
            out.append(sym)
            if len(out) >= limit:
                break

        return out
    
    def get_ticker_price(self, symbol: str) -> Optional[float]:
        """获取最新价格"""
        result = signed_get("/fapi/v1/ticker/price", {'symbol': symbol}, 
                           self.api_key, self.api_secret)
        if result and 'price' in result:
            return float(result['price'])
        return None
    
    def set_leverage(self, symbol: str, leverage: int) -> Dict:
        """设置杠杆"""
        return fast_post("/fapi/v1/leverage", 
                        {"symbol": symbol, "leverage": leverage},
                        self.api_key, self.api_secret)
    
    def set_margin_type(self, symbol: str, margin_type: str = "CROSSED") -> Dict:
        """设置保证金模式"""
        return fast_post("/fapi/v1/marginType",
                        {"symbol": symbol, "marginType": margin_type},
                        self.api_key, self.api_secret)
    
    def set_dual_side_position(self, dual: bool = True) -> Dict:
        """设置双向持仓模式"""
        return fast_post("/fapi/v1/positionSide/dual",
                        {"dualSidePosition": "true" if dual else "false"},
                        self.api_key, self.api_secret)
    
    def place_market_order(self, symbol: str, side: str, quantity: float,
                          position_side: str = None) -> Dict:
        """
        下市价单
        
        Args:
            symbol: 交易对
            side: BUY/SELL
            quantity: 数量
            position_side: LONG/SHORT (双向持仓模式)
        """
        params = {
            "symbol": symbol,
            "side": side.upper(),
            "type": "MARKET",
            "quantity": f"{quantity:.10f}".rstrip("0").rstrip(".")
        }
        
        if position_side:
            params["positionSide"] = position_side.upper()
        
        return signed_post("/fapi/v1/order", params, self.api_key, self.api_secret)
    
    def place_limit_order(self, symbol: str, side: str, quantity: float,
                         price: float, position_side: str = None,
                         time_in_force: str = "GTC") -> Dict:
        """
        下限价单
        
        Args:
            symbol: 交易对
            side: BUY/SELL
            quantity: 数量
            price: 价格
            position_side: LONG/SHORT
            time_in_force: GTC/IOC/FOK
        """
        params = {
            "symbol": symbol,
            "side": side.upper(),
            "type": "LIMIT",
            "quantity": f"{quantity:.10f}".rstrip("0").rstrip("."),
            "price": f"{price:.10f}".rstrip("0").rstrip("."),
            "timeInForce": time_in_force
        }
        
        if position_side:
            params["positionSide"] = position_side.upper()
        
        return signed_post("/fapi/v1/order", params, self.api_key, self.api_secret)
    
    def place_stop_market_order(self, symbol: str, side: str, quantity: float,
                               stop_price: float, position_side: str = None) -> Dict:
        """下止损市价单"""
        params = {
            "symbol": symbol,
            "side": side.upper(),
            "type": "STOP_MARKET",
            "quantity": f"{quantity:.10f}".rstrip("0").rstrip("."),
            "stopPrice": f"{stop_price:.10f}".rstrip("0").rstrip(".")
        }
        
        if position_side:
            params["positionSide"] = position_side.upper()
        
        return signed_post("/fapi/v1/order", params, self.api_key, self.api_secret)
    
    def place_take_profit_market_order(self, symbol: str, side: str, quantity: float,
                                       stop_price: float, position_side: str = None) -> Dict:
        """下止盈市价单"""
        params = {
            "symbol": symbol,
            "side": side.upper(),
            "type": "TAKE_PROFIT_MARKET",
            "quantity": f"{quantity:.10f}".rstrip("0").rstrip("."),
            "stopPrice": f"{stop_price:.10f}".rstrip("0").rstrip(".")
        }
        
        if position_side:
            params["positionSide"] = position_side.upper()
        
        return signed_post("/fapi/v1/order", params, self.api_key, self.api_secret)
    
    def close_position(self, symbol: str, side: str, quantity: float,
                      position_side: str) -> Dict:
        """
        平仓
        
        Args:
            symbol: 交易对
            side: BUY(平空)/SELL(平多)
            quantity: 数量
            position_side: LONG/SHORT
        """
        return self.place_market_order(symbol, side, quantity, position_side)
    
    def cancel_order(self, symbol: str, order_id: int = None,
                    client_order_id: str = None) -> Dict:
        """取消订单"""
        params = {"symbol": symbol}
        if order_id:
            params["orderId"] = order_id
        if client_order_id:
            params["origClientOrderId"] = client_order_id
        
        return signed_delete("/fapi/v1/order", params, self.api_key, self.api_secret)
    
    def cancel_all_orders(self, symbol: str) -> Dict:
        """取消所有订单"""
        return signed_delete("/fapi/v1/allOpenOrders", 
                            {"symbol": symbol}, 
                            self.api_key, self.api_secret)
    
    def get_open_orders(self, symbol: str = None) -> List[Dict]:
        """获取当前挂单"""
        params = {}
        if symbol:
            params["symbol"] = symbol
        
        result = signed_get("/fapi/v1/openOrders", params, self.api_key, self.api_secret)
        return result if isinstance(result, list) else []
    
    def get_klines(self, symbol: str, interval: str = "1h", limit: int = 50) -> List:
        """获取K线数据"""
        try:
            from core.session_manager import SessionManager
            session = SessionManager.get_direct_session()
            
            response = session.get(
                "https://fapi.binance.com/fapi/v1/klines",
                params={"symbol": symbol, "interval": interval, "limit": limit},
                timeout=10
            )
            
            if response.status_code == 200:
                return response.json()
        except Exception:
            pass
        return []
