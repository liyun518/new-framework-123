# -*- coding: utf-8 -*-
"""
持仓管理器 - 管理持仓数据的获取和更新
"""

import time
from typing import Dict, List, Optional
from PyQt5.QtCore import QThread, pyqtSignal

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from api.signed_requests import signed_get, add_http_trace
from utils.helpers import safe_float, fix_symbol

class PositionManager(QThread):
    """持仓管理器，运行在独立线程中"""
    
    # 信号定义
    position_updated = pyqtSignal(dict)      # 持仓数据更新 {symbol: {long: {...}, short: {...}}}
    position_list_updated = pyqtSignal(list) # 持仓列表更新
    lock_positions_updated = pyqtSignal(dict) # 锁仓持仓更新
    error_occurred = pyqtSignal(str)         # 错误信号
    
    def __init__(self, api_manager, logger=None, ws_manager=None, db_manager=None):
        super().__init__()
        self.api_manager = api_manager
        self.logger = logger
        self.ws_manager = ws_manager
        self.db_manager = db_manager
        self.running = True
        self.refresh_interval = 5  # 刷新间隔（秒）
        
        # 缓存
        self._positions_cache: Dict = {}
        self._positions_list_cache: List = []
        self._cache_time = 0
        self._cache_ttl = 5  # 缓存有效期（秒）
        self._orders_cache: Dict = {}  # 委托单缓存 {(symbol, position_side): [orders]}

        self._orders_cache_time = 0.0
        self._orders_cache_ttl = 5.0
        self._orders_cache_symbols = set()

        # 订单快照补拉开关：用于旧止损方案显示/校验（openOrders/openAlgoOrders）。
        # 新自动化(auto_settings)默认不依赖该补拉，关闭时应避免历史残留影响卡片/激活价。
        self._order_snapshot_enabled = True

        self._last_leverage_enrich_ts = 0.0
        self._leverage_enrich_cooldown = 5.0

        self._last_orders_symbol_fetch_ts = 0.0
        self._orders_symbol_fetch_cooldown = 5.0

        # WS增量可能出现残留/丢腿/极小仓位不归零；定期用REST全量纠偏
        self._last_rest_sync_ts = 0.0
        self._rest_sync_interval = 8.0

        # 新symbol进入持仓时，触发一次“重启模式”的REST全量加载 + 订单快照补拉
        self._known_position_symbols = set()
        self._pending_restart_symbols = set()

        self._watch_symbols = {}
        self._watch_symbol_ttl = 25.0

        self._local_protective = {}

        self._api_tag_map = {}

    def get_api_by_tag(self, api_tag: str):
        try:
            m = getattr(self, '_api_tag_map', None)
            if not isinstance(m, dict) or not api_tag:
                return None
            return m.get(str(api_tag))
        except Exception:
            return None

    def set_order_snapshot_enabled(self, enabled: bool) -> None:
        try:
            self._order_snapshot_enabled = bool(enabled)
        except Exception:
            self._order_snapshot_enabled = True
        if not bool(getattr(self, '_order_snapshot_enabled', True)):
            try:
                self._orders_cache = {}
                self._orders_cache_symbols = set()
                self._orders_cache_time = 0.0
                self._watch_symbols = {}
            except Exception:
                pass
    
    def run(self):
        """线程主循环"""
        while self.running:
            try:
                positions_by_symbol = self.fetch_positions()

                # 重要：即便空仓也要发信号（否则UI/DB永远收不到“空仓快照”，残留无法清理）
                try:
                    self.position_updated.emit(positions_by_symbol or {})
                except Exception:
                    pass

                try:
                    self.position_list_updated.emit(list(getattr(self, '_positions_list_cache', None) or []))
                except Exception:
                    pass

                # 检测锁仓（空仓时也发空dict用于清理UI残留）
                try:
                    lock_positions = self._detect_lock_positions(positions_by_symbol or {})
                except Exception:
                    lock_positions = {}
                try:
                    self.lock_positions_updated.emit(lock_positions or {})
                except Exception:
                    pass
                
            except Exception as e:
                if self.logger:
                    self.logger.log(f"持仓监控异常: {e}")
                self.error_occurred.emit(str(e))
            
            time.sleep(self.refresh_interval)
    
    def fetch_positions(self, force_refresh: bool = False) -> Dict:
        """
        获取持仓数据
        
        Returns:
            按币种分组的持仓数据 {symbol: {long: {...}, short: {...}}}
        """
        current_time = time.time()
        
        # 检查缓存
        if not force_refresh and current_time - self._cache_time < self._cache_ttl:
            return self._positions_cache

        # 优先使用WebSocket持仓（User Data Stream）
        if self.ws_manager:
            try:
                ws_positions = self.ws_manager.get_positions_by_symbol()
                # 注意：ACCOUNT_UPDATE 很可能是“增量变更”，不是全量快照。
                # 不能用 ws_positions 直接覆盖全量缓存，否则会出现“老持仓消失/杠杆=1x/PNL异常/止损不显示”。
                if isinstance(ws_positions, dict) and ws_positions:
                    # 周期性REST纠偏：避免WS残留导致“持仓数量比网页多/少”
                    rest_due = False
                    try:
                        now_ts = time.time()
                        rest_due = bool(force_refresh) or (now_ts - float(self._last_rest_sync_ts or 0.0) > float(self._rest_sync_interval or 25.0))
                    except Exception:
                        rest_due = bool(force_refresh)

                    # 若需要REST纠偏：直接走REST分支（本轮不使用WS返回）
                    if not rest_due:
                        base = self._positions_cache.copy() if isinstance(self._positions_cache, dict) else {}
                        merged = base
                        try:
                            for sym, sides in ws_positions.items():
                                if not sym:
                                    continue
                                if not isinstance(sides, dict):
                                    continue
                                if sym not in merged or not isinstance(merged.get(sym), dict):
                                    merged[sym] = {'long': None, 'short': None}
                                # ws_manager 输出通常是 {'long': dict/None, 'short': dict/None}
                                # 这里直接覆盖对应方向（None 表示清空）
                                if 'long' in sides:
                                    merged[sym]['long'] = sides.get('long')
                                if 'short' in sides:
                                    merged[sym]['short'] = sides.get('short')

                                # 额外清理：若WS侧给了极小仓位，也当作无仓
                                try:
                                    for k in ('long', 'short'):
                                        sd = merged[sym].get(k)
                                        if isinstance(sd, dict):
                                            amt = safe_float(sd.get('amount', 0) or 0)
                                            if abs(float(amt or 0)) < 1e-8:
                                                merged[sym][k] = None
                                except Exception:
                                    pass
                                try:
                                    if not merged[sym].get('long') and not merged[sym].get('short'):
                                        merged.pop(sym, None)
                                except Exception:
                                    pass
                        except Exception:
                            merged = ws_positions

                    # 如果WS结果明显比现有缓存少，视为“可能是断线/重连后的部分快照”，
                    # 先合并显示，但强制下一轮走REST补全（杠杆/强平价/保证金/止损合并等）。
                    try:
                        base_n = len(base or {})
                        ws_n = len(ws_positions or {})
                        if base_n > 0 and ws_n > 0 and ws_n < base_n:
                            if self.logger:
                                try:
                                    self.logger.log(f"⚠️ WS持仓可能为部分快照: ws={ws_n} cache={base_n}，将触发REST补全")
                                except Exception:
                                    pass
                            # 让REST分支尽快执行
                            self._cache_time = 0
                    except Exception:
                        pass

                    if not rest_due:
                        self._positions_cache = merged
                        positions_list = self._to_positions_list(self._positions_cache)

                        # 锁仓symbol：同时存在LONG/SHORT，订单快照补拉只需要单腿（未锁仓）symbol
                        locked_syms = set()
                        try:
                            by = {}
                            for p in (positions_list or []):
                                if not isinstance(p, dict):
                                    continue
                                s = str(p.get('symbol') or '').upper().strip()
                                ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                                if not s or ps not in ('LONG', 'SHORT'):
                                    continue
                                try:
                                    amt = float(p.get('amount', 0) or p.get('positionAmt', 0) or 0)
                                except Exception:
                                    amt = 0.0
                                if abs(float(amt or 0)) < 1e-10:
                                    continue
                                if s not in by:
                                    by[s] = set()
                                by[s].add(ps)
                            for s, ss in (by or {}).items():
                                if isinstance(ss, set) and ('LONG' in ss) and ('SHORT' in ss):
                                    locked_syms.add(s)
                        except Exception:
                            locked_syms = set()

                        # 若检测到新币进入持仓：触发一次REST全量加载（等同“重启加载模式”）
                        try:
                            current_syms = set([str(p.get('symbol') or '').upper().strip() for p in (positions_list or []) if isinstance(p, dict) and p.get('symbol')])
                            prev_syms = set(getattr(self, '_known_position_symbols', set()) or set())
                            new_syms = set([s for s in current_syms if s and s not in prev_syms])
                            if new_syms:
                                if self.logger:
                                    try:
                                        self.logger.log(f"🔁 检测到新持仓币对，触发重载: {', '.join(sorted(list(new_syms)))}")
                                    except Exception:
                                        pass
                                # 立即触发一次REST全量（避免“等下一轮/仍走WS分支”导致新币止损不显示）
                                try:
                                    self._pending_restart_symbols = set([str(s).upper().strip() for s in new_syms if s])
                                except Exception:
                                    self._pending_restart_symbols = set()

                                try:
                                    if not hasattr(self, '_watch_symbols') or self._watch_symbols is None:
                                        self._watch_symbols = {}
                                    if isinstance(self._watch_symbols, dict):
                                        exp = time.time() + float(getattr(self, '_watch_symbol_ttl', 25.0) or 25.0)
                                        for s in (new_syms or []):
                                            su = str(s).upper().strip()
                                            if su:
                                                self._watch_symbols[su] = max(float(self._watch_symbols.get(su, 0) or 0), float(exp))
                                except Exception:
                                    pass
                                if not force_refresh:
                                    try:
                                        self._cache_time = 0
                                    except Exception:
                                        pass
                                    try:
                                        self._last_rest_sync_ts = 0
                                    except Exception:
                                        pass
                                    return self.fetch_positions(force_refresh=True)
                        except Exception:
                            pass

                        # 获取委托单信息并合并
                        need_force_orders = False
                        missing_syms = set()
                        try:
                            pos_syms = set([str(p.get('symbol') or '').upper().strip() for p in (positions_list or []) if isinstance(p, dict) and p.get('symbol')])
                            pos_syms = set([s for s in (pos_syms or set()) if s and s not in (locked_syms or set())])
                            cached_syms = set(getattr(self, '_orders_cache_symbols', set()) or set())
                            first_fetch = not hasattr(self, '_orders_first_fetch_done')
                            
                            # 关键修复：启动时（缓存为空或首次查询）强制查询所有持仓的委托
                            # 解决重启后VETUSDT/ENAUSDT等已有委托的币对不显示的问题
                            if (not cached_syms or first_fetch) and pos_syms:
                                need_force_orders = True
                                missing_syms = pos_syms
                                if self.logger:
                                    try:
                                        reason = "首次查询" if first_fetch else "缓存为空"
                                        self.logger.log(f"🔄 WS分支强制查询委托 ({reason}): {', '.join(sorted(list(pos_syms)))}")
                                    except Exception:
                                        pass
                                if first_fetch:
                                    self._orders_first_fetch_done = True
                            elif pos_syms and (not pos_syms.issubset(cached_syms)):
                                need_force_orders = True
                                missing_syms = set([s for s in pos_syms if s and s not in cached_syms])
                        except Exception:
                            need_force_orders = False

                        # 新币/缺字段：在一段时间内反复补拉订单快照，避免“委托稍晚创建导致运行中看不到止损”
                        try:
                            noww = time.time()
                            ws = getattr(self, '_watch_symbols', None)
                            if isinstance(ws, dict) and ws:
                                cur_syms = set([str(p.get('symbol') or '').upper().strip() for p in (positions_list or []) if isinstance(p, dict) and p.get('symbol')])
                                to_del = []
                                for s, exp in list(ws.items()):
                                    su = str(s).upper().strip()
                                    if not su:
                                        to_del.append(s)
                                        continue
                                    if su not in cur_syms:
                                        to_del.append(s)
                                        continue
                                    try:
                                        if float(exp or 0) < noww:
                                            to_del.append(s)
                                            continue
                                    except Exception:
                                        pass
                                for k in to_del:
                                    ws.pop(k, None)
                                if ws:
                                    missing_syms = set(missing_syms or set()).union(set([str(s).upper().strip() for s in ws.keys() if s]))
                                    need_force_orders = True
                        except Exception:
                            pass

                        # 额外：即便symbol在缓存里，如果缺少保护类订单（止损/止盈/跟踪）也强制补拉
                        try:
                            def _has_protective(sym_u: str, ps_u: str) -> bool:
                                try:
                                    orders = (getattr(self, '_orders_cache', None) or {}).get((sym_u, ps_u), [])
                                    if not orders:
                                        orders = (getattr(self, '_orders_cache', None) or {}).get((sym_u, 'BOTH'), [])
                                    for o in (orders or []):
                                        if not isinstance(o, dict):
                                            continue
                                        t = str(o.get('type') or '').upper()
                                        rt = str(o.get('raw_type') or '').upper()
                                        t2 = rt or t
                                        if ('STOP' in t2) or ('TAKE_PROFIT' in t2) or ('TRAIL' in t2):
                                            return True
                                except Exception:
                                    return False
                                return False

                            for p in (positions_list or []):
                                if not isinstance(p, dict):
                                    continue
                                s = str(p.get('symbol') or '').upper().strip()
                                ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                                if not s or ps not in ('LONG', 'SHORT'):
                                    continue
                                if s in (locked_syms or set()):
                                    continue
                                if not _has_protective(s, ps):
                                    missing_syms.add(s)
                                    need_force_orders = True

                                    # watch：仅首次加入，避免每轮刷新都延长TTL导致无限补拉
                                    try:
                                        if not hasattr(self, '_watch_symbols') or self._watch_symbols is None:
                                            self._watch_symbols = {}
                                        if isinstance(self._watch_symbols, dict):
                                            su = str(s).upper().strip()
                                            if su and su not in self._watch_symbols:
                                                exp = time.time() + float(getattr(self, '_watch_symbol_ttl', 25.0) or 25.0)
                                                self._watch_symbols[su] = float(exp)
                                    except Exception:
                                        pass
                        except Exception:
                            pass

                        # WS增量通常不含杠杆/强平价/保证金类型等字段；对“缺字段”的新symbol快速用REST补齐
                        try:
                            now_ts = time.time()
                            if now_ts - float(self._last_leverage_enrich_ts or 0.0) >= float(self._leverage_enrich_cooldown or 2.0):
                                need_syms = set()
                                for p in (positions_list or []):
                                    if not isinstance(p, dict):
                                        continue
                                    s = str(p.get('symbol') or '').upper().strip()
                                    if not s:
                                        continue
                                    lev = p.get('leverage', None)
                                    liq = p.get('liquidation_price', None)
                                    mt = p.get('margin_type', None)
                                    if lev is None or liq is None or mt is None:
                                        need_syms.add(s)
                                if need_syms:
                                    self._enrich_leverage_fields_via_rest(need_syms)
                                    self._last_leverage_enrich_ts = now_ts
                        except Exception:
                            pass

                        self._fetch_and_merge_orders(positions_list, force=bool(need_force_orders), target_symbols=set([s for s in (missing_syms or set()) if s and s not in (locked_syms or set())]))

                        # watch收敛：一旦止损/止盈/跟踪任意出现，即认为已补齐（否则会继续补拉直到过期）
                        try:
                            ws = getattr(self, '_watch_symbols', None)
                            if isinstance(ws, dict) and ws:
                                done = set()
                                for p in (positions_list or []):
                                    if not isinstance(p, dict):
                                        continue
                                    su = str(p.get('symbol') or '').upper().strip()
                                    if not su or su not in ws:
                                        continue
                                    if str(p.get('stop_loss_price') or '').strip() or str(p.get('take_profit_price') or '').strip() or str(p.get('trailing_price') or '').strip():
                                        done.add(su)
                                for su in done:
                                    ws.pop(su, None)
                        except Exception:
                            pass

                        # 自动检测并清理残留单
                        try:
                            self._detect_and_clear_dust_positions(positions_list)
                        except Exception:
                            pass

                        # DB投影：写入最终快照（用于UI统一读源）
                        try:
                            if getattr(self, 'db_manager', None) is not None:
                                self.db_manager.replace_current_positions(list(positions_list or []))
                        except Exception:
                            pass

                        self._positions_list_cache = positions_list
                        self._cache_time = current_time
                        try:
                            self._known_position_symbols = set([str(p.get('symbol') or '').upper().strip() for p in (positions_list or []) if isinstance(p, dict) and p.get('symbol')])
                        except Exception:
                            self._known_position_symbols = set()
                        self.position_list_updated.emit(self._positions_list_cache)
                        return self._positions_cache
            except Exception:
                pass
        
        positions_by_symbol = {}
        
        try:
            apis = []
            try:
                if hasattr(self.api_manager, 'get_all_apis'):
                    apis = self.api_manager.get_all_apis() or []
            except Exception:
                apis = []
            if not apis:
                api = self.api_manager.get_read_api()
                if api:
                    apis = [api]
            if not apis:
                return positions_by_symbol

            try:
                now_ts0 = float(time.time())
            except Exception:
                now_ts0 = 0.0
            try:
                last_ts0 = float(getattr(self, '_pos_apis_trace_ts', 0.0) or 0.0)
            except Exception:
                last_ts0 = 0.0
            if now_ts0 <= 0 or last_ts0 <= 0 or (now_ts0 - last_ts0) >= 10.0:
                try:
                    hints = []
                    for i, it in enumerate(apis):
                        try:
                            k = it[0]
                        except Exception:
                            k = None
                        if k:
                            try:
                                hints.append(f"{int(i)}_{str(k)[-6:]}")
                            except Exception:
                                hints.append(str(i))
                    add_http_trace({
                        'ts': float(time.time()),
                        'method': 'POS_APIS',
                        'endpoint': '/POS_APIS',
                        'status': None,
                        'elapsed_ms': None,
                        'params': {
                            'count': int(len(apis) if isinstance(apis, list) else 0),
                            'hints': hints,
                        },
                    })
                    self._pos_apis_trace_ts = now_ts0
                except Exception:
                    pass

            try:
                self._api_tag_map = {}
            except Exception:
                pass
            
            positions_list = []

            def _pick_slot(prev: Optional[Dict], cur: Dict) -> Dict:
                try:
                    if not isinstance(prev, dict):
                        return cur
                    a1 = abs(float(prev.get('amount', 0) or 0))
                    a2 = abs(float(cur.get('amount', 0) or 0))
                    return cur if a2 > a1 else prev
                except Exception:
                    return cur

            for api_idx, api in enumerate(apis):
                try:
                    key, secret = api
                except Exception:
                    continue
                if not key or not secret:
                    continue
                try:
                    tag = f"{int(api_idx)}_{str(key)[-6:]}"
                except Exception:
                    tag = str(api_idx)
                try:
                    self._api_tag_map[str(tag)] = (key, secret)
                except Exception:
                    pass

                data = signed_get("/fapi/v2/positionRisk", key=key, secret=secret)
                if not isinstance(data, list):
                    if isinstance(data, dict):
                        code = data.get('code')
                        msg = data.get('msg')
                        if self.logger:
                            try:
                                self.logger.log(f"获取持仓数据失败: code={code} msg={msg}")
                            except Exception:
                                pass
                    continue

                try:
                    now_ts1 = float(time.time())
                except Exception:
                    now_ts1 = 0.0
                try:
                    m3 = getattr(self, '_pos_risk_sum_ts', None)
                    if not isinstance(m3, dict):
                        m3 = {}
                        self._pos_risk_sum_ts = m3
                except Exception:
                    m3 = {}
                    try:
                        self._pos_risk_sum_ts = m3
                    except Exception:
                        pass
                try:
                    last3 = float(m3.get(str(tag), 0.0) or 0.0)
                except Exception:
                    last3 = 0.0
                if now_ts1 <= 0 or last3 <= 0 or (now_ts1 - last3) >= 6.0:
                    try:
                        nz = []
                        for it2 in data:
                            if not isinstance(it2, dict):
                                continue
                            sym2 = str(it2.get('symbol') or '').upper().strip()
                            if not sym2:
                                continue
                            try:
                                amt2 = safe_float(it2.get('positionAmt', 0))
                            except Exception:
                                amt2 = 0.0
                            if abs(float(amt2 or 0)) < 1e-8:
                                continue
                            ps2 = str(it2.get('positionSide') or '').upper().strip()
                            try:
                                pnl2 = safe_float(it2.get('unRealizedProfit', 0))
                            except Exception:
                                pnl2 = 0.0
                            nz.append({'symbol': sym2, 'positionSide': ps2, 'amt': float(amt2), 'pnl': float(pnl2)})
                            if len(nz) >= 6:
                                break
                        add_http_trace({
                            'ts': float(time.time()),
                            'method': 'POS_RISK',
                            'endpoint': '/POS_RISK_SUM',
                            'status': 200,
                            'elapsed_ms': None,
                            'params': {
                                'api_tag': str(tag),
                                'key_hint': str(key)[-6:] if key else None,
                                'nonzero_n': int(len(nz)),
                                'sample': nz,
                            },
                        })
                        m3[str(tag)] = now_ts1
                    except Exception:
                        pass

                for p in data:
                    try:
                        symbol = p.get("symbol", "")
                        if not symbol:
                            continue

                        amt = safe_float(p.get("positionAmt", 0))
                        if abs(amt) < 1e-8:
                            continue

                        entry_price = safe_float(p.get("entryPrice", 0))
                        mark_price = safe_float(p.get("markPrice", 0))
                        unrealized_profit = safe_float(p.get("unRealizedProfit", 0))
                        leverage = int(safe_float(p.get("leverage", 1)))
                        liquidation_price = safe_float(p.get("liquidationPrice", 0))
                        margin_type = p.get("marginType", "cross")

                        try:
                            position_initial_margin = safe_float(p.get("positionInitialMargin", 0) or 0)
                        except Exception:
                            position_initial_margin = 0.0
                        try:
                            isolated_margin = safe_float(p.get("isolatedMargin", 0) or 0)
                        except Exception:
                            isolated_margin = 0.0
                        try:
                            initial_margin = safe_float(p.get("initialMargin", 0) or 0)
                        except Exception:
                            initial_margin = 0.0

                        margin_u = 0.0
                        try:
                            if float(position_initial_margin or 0) > 0:
                                margin_u = float(position_initial_margin)
                            elif float(isolated_margin or 0) > 0:
                                margin_u = float(isolated_margin)
                            elif float(initial_margin or 0) > 0:
                                margin_u = float(initial_margin)
                        except Exception:
                            margin_u = 0.0

                        # 兜底：部分接口/权限下 margin 字段可能为0，用名义价值/杠杆估算
                        try:
                            if float(margin_u or 0) <= 0:
                                px0 = float(mark_price or 0)
                                if px0 <= 0:
                                    px0 = float(entry_price or 0)
                                lev0 = int(leverage or 1)
                                if lev0 < 1:
                                    lev0 = 1
                                if float(px0 or 0) > 0 and float(amt or 0) != 0:
                                    margin_u = abs(float(amt)) * float(px0) / float(lev0)
                        except Exception:
                            pass

                        if amt > 0:
                            position_side = "LONG"
                            amount = amt
                        else:
                            position_side = "SHORT"
                            amount = abs(amt)

                        position_data = {
                            "symbol": symbol,
                            "amount": amount,
                            "entry_price": entry_price,
                            "mark_price": mark_price,
                            "pnl": unrealized_profit,
                            "position_side": position_side,
                            "leverage": leverage,
                            "liquidation_price": liquidation_price,
                            "margin_type": margin_type,
                            "margin_u": margin_u,
                            "position_initial_margin": position_initial_margin,
                            "isolated_margin": isolated_margin,
                            "initial_margin": initial_margin,
                            "api_tag": str(tag),
                        }

                        positions_list.append(position_data)

                        if symbol not in positions_by_symbol:
                            positions_by_symbol[symbol] = {"long": None, "short": None}

                        if position_side == "LONG":
                            positions_by_symbol[symbol]["long"] = _pick_slot(positions_by_symbol[symbol].get("long"), position_data)
                        else:
                            positions_by_symbol[symbol]["short"] = _pick_slot(positions_by_symbol[symbol].get("short"), position_data)

                    except Exception:
                        continue

            try:
                positions_list = self._to_positions_list(positions_by_symbol)
            except Exception:
                pass
            
            # 获取委托单信息并合并到持仓数据
            try:
                if not bool(getattr(self, '_order_snapshot_enabled', True)):
                    raise Exception('order snapshot disabled')

                locked_syms = set()
                try:
                    by = {}
                    for p in (positions_list or []):
                        if not isinstance(p, dict):
                            continue
                        s = str(p.get('symbol') or '').upper().strip()
                        ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                        if not s or ps not in ('LONG', 'SHORT'):
                            continue
                        try:
                            amt = float(p.get('amount', 0) or p.get('positionAmt', 0) or 0)
                        except Exception:
                            amt = 0.0
                        if abs(float(amt or 0)) < 1e-10:
                            continue
                        if s not in by:
                            by[s] = set()
                        by[s].add(ps)
                    for s, ss in (by or {}).items():
                        if isinstance(ss, set) and ('LONG' in ss) and ('SHORT' in ss):
                            locked_syms.add(s)
                except Exception:
                    locked_syms = set()

                # 新symbol进入持仓：对新symbol按symbol补拉订单快照（多API聚合），等效于“重启后马上显示止损/止盈”
                new_syms = set()
                try:
                    pend = getattr(self, '_pending_restart_symbols', None)
                    if isinstance(pend, set) and pend:
                        new_syms = set([str(s).upper().strip() for s in pend if s])
                except Exception:
                    new_syms = set()
                if not new_syms:
                    try:
                        current_syms = set([str(p.get('symbol') or '').upper().strip() for p in (positions_list or []) if isinstance(p, dict) and p.get('symbol')])
                        prev_syms = set(getattr(self, '_known_position_symbols', set()) or set())
                        new_syms = set([s for s in current_syms if s and s not in prev_syms])
                    except Exception:
                        new_syms = set()

                if new_syms:
                    self._fetch_and_merge_orders(positions_list, force=True, target_symbols=set([s for s in (new_syms or set()) if s and s not in (locked_syms or set())]))
                else:
                    cur_syms = set([str(p.get('symbol') or '').upper().strip() for p in (positions_list or []) if isinstance(p, dict) and p.get('symbol')])
                    cur_syms = set([s for s in (cur_syms or set()) if s and s not in (locked_syms or set())])
                    if cur_syms:
                        # 关键修复：启动时（缓存为空或首次查询）强制查询，否则使用缓存
                        cached_syms = set(getattr(self, '_orders_cache_symbols', set()) or set())
                        first_fetch = not hasattr(self, '_orders_first_fetch_done')
                        force_query = (not cached_syms) or first_fetch  # 启动时或首次查询，强制查询
                        
                        if force_query and self.logger:
                            try:
                                reason = "首次查询" if first_fetch else "缓存为空"
                                self.logger.log(f"🔄 REST分支强制查询委托 ({reason}): {', '.join(sorted(list(cur_syms)))}")
                            except Exception:
                                pass
                        
                        self._fetch_and_merge_orders(positions_list, force=force_query, target_symbols=set(cur_syms))
                        
                        if first_fetch:
                            self._orders_first_fetch_done = True
            except Exception:
                pass

            # REST分支也做watch补拉（防止新币止损创建晚于第一次REST）
            try:
                if not bool(getattr(self, '_order_snapshot_enabled', True)):
                    raise Exception('order snapshot disabled')

                noww = time.time()
                ws = getattr(self, '_watch_symbols', None)
                if isinstance(ws, dict) and ws:
                    cur_syms = set([str(p.get('symbol') or '').upper().strip() for p in (positions_list or []) if isinstance(p, dict) and p.get('symbol')])
                    to_del = []
                    for s, exp in list(ws.items()):
                        su = str(s).upper().strip()
                        if not su or su not in cur_syms:
                            to_del.append(s)
                            continue
                        try:
                            if float(exp or 0) < noww:
                                to_del.append(s)
                        except Exception:
                            pass
                    for k in to_del:
                        ws.pop(k, None)
                    watch_syms = set([str(s).upper().strip() for s in (ws or {}).keys() if s])
                    if watch_syms:
                        watch_syms = set([s for s in (watch_syms or set()) if s and s not in (locked_syms or set())])
                        if watch_syms:
                            self._fetch_and_merge_orders(positions_list, force=True, target_symbols=set(watch_syms))
                        done = set()
                        for p in (positions_list or []):
                            if not isinstance(p, dict):
                                continue
                            su = str(p.get('symbol') or '').upper().strip()
                            if not su or su not in ws:
                                continue
                            if str(p.get('stop_loss_price') or '').strip() or str(p.get('take_profit_price') or '').strip() or str(p.get('trailing_price') or '').strip():
                                done.add(su)
                        for su in done:
                            ws.pop(su, None)
            except Exception:
                pass

            # 自动检测并清理残留单
            try:
                self._detect_and_clear_dust_positions(positions_list)
            except Exception:
                pass

            # DB投影：写入最终快照（用于UI统一读源）
            try:
                if getattr(self, 'db_manager', None) is not None:
                    self.db_manager.replace_current_positions(list(positions_list or []))
            except Exception:
                pass

            # 更新缓存
            self._positions_cache = positions_by_symbol
            self._positions_list_cache = positions_list
            self._cache_time = current_time
            try:
                self._last_rest_sync_ts = time.time()
            except Exception:
                self._last_rest_sync_ts = current_time

            try:
                self._known_position_symbols = set([str(p.get('symbol') or '').upper().strip() for p in (positions_list or []) if isinstance(p, dict) and p.get('symbol')])
            except Exception:
                self._known_position_symbols = set()

            try:
                self._pending_restart_symbols = set()
            except Exception:
                pass

            try:
                self.position_list_updated.emit(self._positions_list_cache)
            except Exception:
                pass

            return self._positions_cache

        except Exception as e:
            if self.logger:
                try:
                    self.logger.log(f"获取持仓数据失败: {e}")
                except Exception:
                    pass
            return self._positions_cache

    def _to_positions_list(self, positions_by_symbol: Dict) -> List[Dict]:
        positions_list: List[Dict] = []
        for symbol, sides in (positions_by_symbol or {}).items():
            if not isinstance(sides, dict):
                continue
            if sides.get('long'):
                positions_list.append(sides['long'])
            if sides.get('short'):
                positions_list.append(sides['short'])
        return positions_list

    def _enrich_leverage_fields_via_rest(self, symbols: set):
        try:
            if not symbols:
                return
            api = self.api_manager.get_read_api()
            if not api:
                return
            key, secret = api

            data = signed_get("/fapi/v2/positionRisk", key=key, secret=secret)
            if not isinstance(data, list):
                return

            target = set([str(s).upper().strip() for s in (symbols or set()) if s])
            if not target:
                return

            for it in data:
                if not isinstance(it, dict):
                    continue
                sym = str(it.get('symbol') or '').upper().strip()
                if not sym or sym not in target:
                    continue
                try:
                    amt = safe_float(it.get('positionAmt', 0))
                except Exception:
                    amt = 0.0
                if abs(float(amt or 0)) < 1e-10:
                    continue
                position_side = 'LONG' if float(amt) > 0 else 'SHORT'

                try:
                    leverage = int(safe_float(it.get('leverage', 0) or 0))
                except Exception:
                    leverage = 0
                liquidation_price = safe_float(it.get('liquidationPrice', 0) or 0)
                margin_type = it.get('marginType', '')

                try:
                    position_initial_margin = safe_float(it.get('positionInitialMargin', 0) or 0)
                except Exception:
                    position_initial_margin = 0.0
                try:
                    isolated_margin = safe_float(it.get('isolatedMargin', 0) or 0)
                except Exception:
                    isolated_margin = 0.0
                try:
                    initial_margin = safe_float(it.get('initialMargin', 0) or 0)
                except Exception:
                    initial_margin = 0.0

                margin_u = 0.0
                try:
                    if float(position_initial_margin or 0) > 0:
                        margin_u = float(position_initial_margin)
                    elif float(isolated_margin or 0) > 0:
                        margin_u = float(isolated_margin)
                    elif float(initial_margin or 0) > 0:
                        margin_u = float(initial_margin)
                except Exception:
                    margin_u = 0.0

                # 兜底：当保证金字段缺失/为0时，用名义价值/杠杆估算
                try:
                    if float(margin_u or 0) <= 0:
                        try:
                            amt0 = float(amt or 0)
                        except Exception:
                            amt0 = 0.0
                        try:
                            mp0 = float(it.get('markPrice', 0) or 0)
                        except Exception:
                            mp0 = 0.0
                        if mp0 <= 0:
                            try:
                                mp0 = float(it.get('entryPrice', 0) or 0)
                            except Exception:
                                mp0 = 0.0
                        try:
                            lev0 = int(leverage or 1)
                        except Exception:
                            lev0 = 1
                        if lev0 < 1:
                            lev0 = 1
                        if float(mp0 or 0) > 0 and abs(float(amt0 or 0)) > 0:
                            margin_u = abs(float(amt0)) * float(mp0) / float(lev0)
                except Exception:
                    pass

                # 合并进缓存：只补齐缺字段，不覆盖amount/entry/pnl等WS增量更实时的字段
                try:
                    if sym in self._positions_cache and isinstance(self._positions_cache.get(sym), dict):
                        slot = 'long' if position_side == 'LONG' else 'short'
                        cur = self._positions_cache[sym].get(slot)
                        if isinstance(cur, dict):
                            if cur.get('leverage') is None and leverage > 0:
                                cur['leverage'] = leverage
                            if cur.get('liquidation_price') is None and liquidation_price > 0:
                                cur['liquidation_price'] = liquidation_price
                            if cur.get('margin_type') is None and margin_type:
                                cur['margin_type'] = margin_type
                            try:
                                cur_mu = cur.get('margin_u', None)
                                if (cur_mu is None or float(cur_mu or 0) <= 0) and float(margin_u or 0) > 0:
                                    cur['margin_u'] = float(margin_u)
                            except Exception:
                                pass
                            try:
                                cur_pim = cur.get('position_initial_margin', None)
                                if (cur_pim is None or float(cur_pim or 0) <= 0) and float(position_initial_margin or 0) > 0:
                                    cur['position_initial_margin'] = float(position_initial_margin)
                            except Exception:
                                pass
                            try:
                                cur_im = cur.get('isolated_margin', None)
                                if (cur_im is None or float(cur_im or 0) <= 0) and float(isolated_margin or 0) > 0:
                                    cur['isolated_margin'] = float(isolated_margin)
                            except Exception:
                                pass
                            try:
                                cur_initm = cur.get('initial_margin', None)
                                if (cur_initm is None or float(cur_initm or 0) <= 0) and float(initial_margin or 0) > 0:
                                    cur['initial_margin'] = float(initial_margin)
                            except Exception:
                                pass
                except Exception:
                    pass
        except Exception:
            return
    
    def _detect_lock_positions(self, positions_by_symbol: Dict) -> Dict:
        """检测锁仓持仓（同时有多单和空单）"""
        lock_positions = {}
        
        for symbol, sides in positions_by_symbol.items():
            if sides.get("long") and sides.get("short"):
                lock_positions[symbol] = {
                    "long": sides["long"],
                    "short": sides["short"],
                    "total_pnl": sides["long"]["pnl"] + sides["short"]["pnl"]
                }
        
        return lock_positions
    
    def get_positions(self) -> Dict:
        """获取缓存的持仓数据"""
        return self._positions_cache
    
    def get_positions_list(self) -> List:
        """获取缓存的持仓列表"""
        return self._positions_list_cache
    
    def get_lock_positions(self) -> Dict:
        """获取锁仓持仓"""
        return self._detect_lock_positions(self._positions_cache)

    def has_open_orders(self, symbol: str) -> bool:
        """检查某币种是否存在未成交委托（普通挂单/算法订单）"""
        sym = fix_symbol(symbol)
        try:
            for (s, _pos_side), orders in (self._orders_cache or {}).items():
                try:
                    s2 = fix_symbol(s)
                except Exception:
                    s2 = str(s or '')
                if orders:
                    try:
                        if s2 == sym:
                            return True
                        if str(s2).endswith(str(sym)) or str(sym).endswith(str(s2)):
                            return True
                    except Exception:
                        if s2 == sym:
                            return True
        except Exception:
            return False
        return False

    def get_open_orders(self, symbol: str) -> List[Dict]:
        """获取某币种的未成交委托（合并LONG/SHORT/BOTH等positionSide）"""
        sym = fix_symbol(symbol)
        result: List[Dict] = []
        try:
            for (s, _pos_side), orders in (self._orders_cache or {}).items():
                if s == sym and orders:
                    result.extend(list(orders))
        except Exception:
            return []
        return result

    def record_stop_loss(self, symbol: str, position_side: str, stop_price: float) -> None:
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return
            try:
                price_str = f"{float(stop_price):.8g}" if float(stop_price) > 0 else ''
            except Exception:
                price_str = str(stop_price)
            det = f"STOP_MARKET 价格:{price_str}"
            try:
                self._local_protective[(sym_u, ps_u, 'SL')] = {'price': price_str, 'detail': det, 'ts': time.time()}
            except Exception:
                pass
            try:
                if getattr(self, 'db_manager', None) is not None and price_str:
                    self.db_manager.upsert_current_position_protective(sym_u, ps_u, stop_loss_price=price_str, stop_loss_detail=det)
            except Exception:
                pass
        except Exception:
            return

    def record_take_profit(self, symbol: str, position_side: str, take_profit_price: float) -> None:
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return
            try:
                price_str = f"{float(take_profit_price):.8g}" if float(take_profit_price) > 0 else ''
            except Exception:
                price_str = str(take_profit_price)
            det = f"TAKE_PROFIT 价格:{price_str}"
            try:
                self._local_protective[(sym_u, ps_u, 'TP')] = {'price': price_str, 'detail': det, 'ts': time.time()}
            except Exception:
                pass
            try:
                if getattr(self, 'db_manager', None) is not None and price_str:
                    self.db_manager.upsert_current_position_protective(sym_u, ps_u, take_profit_price=price_str, take_profit_detail=det)
            except Exception:
                pass
        except Exception:
            return

    def record_trailing(self, symbol: str, position_side: str, activation_price: float, callback_rate: float = None) -> None:
        try:
            sym_u = str(symbol or '').upper().strip()
            ps_u = str(position_side or '').upper().strip()
            if not sym_u or ps_u not in ('LONG', 'SHORT'):
                return
            try:
                price_str = f"{float(activation_price):.8g}" if float(activation_price) > 0 else ''
            except Exception:
                price_str = str(activation_price)
            try:
                cb = float(callback_rate) if callback_rate is not None else None
            except Exception:
                cb = None
            det = f"TRAILING 价格:{price_str} 回调:{cb}%" if cb is not None else f"TRAILING 价格:{price_str}"
            try:
                self._local_protective[(sym_u, ps_u, 'TRAIL')] = {'price': price_str, 'detail': det, 'ts': time.time()}
            except Exception:
                pass
            try:
                if getattr(self, 'db_manager', None) is not None and price_str:
                    self.db_manager.upsert_current_position_protective(sym_u, ps_u, trailing_price=price_str, trailing_detail=det)
            except Exception:
                pass
        except Exception:
            return
    
    def set_refresh_interval(self, interval: int):
        """设置刷新间隔"""
        try:
            iv = int(interval)
        except Exception:
            iv = 2
        self.refresh_interval = max(1, iv)
        try:
            self._cache_ttl = float(self.refresh_interval)
        except Exception:
            self._cache_ttl = 2
    
    def stop(self):
        """停止监控"""
        self.running = False
    
    def refresh_now(self):
        """立即刷新（包括强制刷新委托数据）"""
        # 清空委托缓存，强制重新查询
        try:
            self._orders_cache_time = 0
            self._orders_cache = {}
        except Exception:
            pass
        
        positions = self.fetch_positions(force_refresh=True)
        try:
            self.position_updated.emit(positions or {})
        except Exception:
            pass
        try:
            self.position_list_updated.emit(list(getattr(self, '_positions_list_cache', None) or []))
        except Exception:
            pass
    
    def _detect_and_clear_dust_positions(self, positions_list: List[Dict]):
        """检测并清理残留单（真实平仓小额持仓）
        
        残留单定义：
        1. 价值极小（< 0.1U）
        2. 数据库中没有对应的正常持仓记录
        
        注意：不按数量判断，因为BTC等高价币种即使数量很小价值也很大
        """
        try:
            if not positions_list or not isinstance(positions_list, list):
                return
            
            # 初始化已清理缓存
            if not hasattr(self, '_cleared_dust_positions'):
                self._cleared_dust_positions = set()
            
            # 残留单阈值：只按价值判断（< 0.1U）
            dust_value_threshold = 0.1  # 价值小于0.1U才清理
            dust_positions = []
            
            for pos in positions_list:
                if not isinstance(pos, dict):
                    continue
                
                symbol = str(pos.get('symbol', '')).upper().strip()
                if not symbol:
                    continue
                
                try:
                    amount = abs(float(pos.get('amount', 0) or 0))
                except Exception:
                    amount = 0.0
                
                if amount <= 0:
                    continue  # 数量为0，跳过
                
                # 获取持仓保证金（优先使用API返回的保证金字段）
                try:
                    position_initial_margin = float(pos.get('position_initial_margin', 0) or pos.get('positionInitialMargin', 0) or 0)
                    isolated_margin = float(pos.get('isolated_margin', 0) or pos.get('isolatedMargin', 0) or 0)
                    margin_u = float(pos.get('margin_u', 0) or 0)
                    
                    # 优先使用持仓初始保证金，其次逐仓保证金，最后用margin_u
                    position_margin = position_initial_margin if position_initial_margin > 0 else (isolated_margin if isolated_margin > 0 else margin_u)
                    
                    # 如果没有保证金字段，通过名义价值/杠杆计算
                    if position_margin <= 0:
                        mark_price = float(pos.get('mark_price', 0) or pos.get('markPrice', 0) or 0)
                        entry_price = float(pos.get('entry_price', 0) or pos.get('entryPrice', 0) or 0)
                        current_price = mark_price if mark_price > 0 else entry_price
                        leverage = int(pos.get('leverage', 1) or 1)
                        if leverage < 1:
                            leverage = 1
                        
                        if current_price > 0:
                            notional_value = amount * current_price
                            position_margin = notional_value / leverage
                        else:
                            continue  # 没有价格信息，不清理（安全起见）
                    
                except Exception:
                    continue  # 计算失败，不清理（安全起见）
                
                # 检查是否为残留单（按保证金判断）
                if position_margin < dust_value_threshold:
                    position_side = str(pos.get('position_side', '') or pos.get('positionSide', '')).upper().strip()
                    
                    # 检查数据库中是否有正常持仓记录
                    is_normal_position = False
                    try:
                        if hasattr(self, 'db_manager') and self.db_manager:
                            db_pos = self.db_manager.get_current_position(symbol, position_side)
                            if db_pos:
                                # 计算数据库中持仓的价值
                                db_amount = abs(float(db_pos.get('amount', 0) or 0))
                                db_entry = float(db_pos.get('entry_price', 0) or 0)
                                if db_amount > 0 and db_entry > 0:
                                    db_value = db_amount * db_entry
                                    if db_value >= dust_value_threshold:
                                        is_normal_position = True  # 数据库中有正常持仓，不清理
                    except Exception:
                        pass
                    
                    if is_normal_position:
                        continue  # 跳过正常持仓
                    
                    # 检查是否已经尝试清理过
                    dust_key = (symbol, position_side)
                    if dust_key not in self._cleared_dust_positions:
                        dust_positions.append({
                            'symbol': symbol,
                            'position_side': position_side,
                            'amount': amount,
                            'margin': position_margin,
                            'key': dust_key
                        })
            
            # 真实平仓残留单
            if dust_positions:
                for dust in dust_positions:
                    try:
                        symbol = dust['symbol']
                        position_side = dust['position_side']
                        amount = dust['amount']
                        dust_key = dust['key']
                        
                        # 标记为已处理（避免重复尝试）
                        self._cleared_dust_positions.add(dust_key)
                        
                        # 调用市价平仓
                        side = 'SELL' if position_side == 'LONG' else 'BUY'
                        
                        margin = dust.get('margin', 0)
                        
                        if self.logger:
                            try:
                                self.logger.log(f"🧹 检测到残留单，尝试平仓: {symbol} {position_side} 数量={amount} 保证金={margin:.4f}U")
                            except Exception:
                                pass
                        
                        # 使用市价单平仓
                        try:
                            from api.signed_requests import fast_post
                            
                            # 获取API密钥
                            api = None
                            try:
                                if hasattr(self, 'api_manager') and self.api_manager:
                                    api = self.api_manager.get_read_api()
                            except Exception:
                                pass
                            
                            if not api:
                                if self.logger:
                                    self.logger.log(f"⚠️ 无法获取API密钥，跳过残留单清理: {symbol}")
                                continue
                            
                            key, secret = api
                            
                            # 市价平仓（不需要reduceOnly参数，因为指定了positionSide就是平仓）
                            params = {
                                "symbol": symbol,
                                "side": side,
                                "positionSide": position_side,
                                "type": "MARKET",
                                "quantity": str(amount)
                            }
                            
                            result = fast_post("/fapi/v1/order", params, key, secret)
                            
                            if isinstance(result, dict) and result.get('orderId'):
                                if self.logger:
                                    self.logger.log(f"✅ 残留单已平仓: {symbol} {position_side} 数量={amount} 订单ID={result.get('orderId')}")
                            else:
                                if self.logger:
                                    self.logger.log(f"⚠️ 残留单平仓失败: {symbol} {position_side} 返回={result}")
                        
                        except Exception as e:
                            if self.logger:
                                try:
                                    self.logger.log(f"❌ 残留单平仓异常: {symbol} {position_side} 错误={e}")
                                except Exception:
                                    pass
                    
                    except Exception as e:
                        if self.logger:
                            try:
                                self.logger.log(f"处理残留单失败: {dust.get('symbol')} {e}")
                            except Exception:
                                pass
        except Exception as e:
            if self.logger:
                try:
                    self.logger.log(f"检测残留单异常: {e}")
                except Exception:
                    pass
    
    def _fetch_and_merge_orders(self, positions_list: List[Dict], force: bool = False, target_symbols: set = None):
        """获取委托单信息并合并到持仓数据"""
        try:
            now_ts = time.time()
            
            # 优化：大幅提高缓存时间到60秒，减少查询频率，避免数据闪烁
            # 只有在手工刷新或新币对时才强制查询
            if not force:
                try:
                    cache_ttl = 60.0  # 从6秒提高到60秒，大幅减少查询频率
                    if now_ts - float(self._orders_cache_time or 0.0) < cache_ttl:
                        # 关键修复：缓存命中时直接返回，不设置checked标志
                        # 避免错误地将checked=1传给数据库，导致清空委托数据
                        return
                except Exception:
                    pass

            # 重要：下单使用轮换 trade_api_list；若只用 read_api 查询 openOrders/openAlgoOrders
            # 则会导致“新开币对止损/止盈永远查不到”。这里对缺失symbol补拉时聚合所有API。
            apis = []
            try:
                if hasattr(self.api_manager, 'get_all_apis'):
                    apis = self.api_manager.get_all_apis() or []
            except Exception:
                apis = []
            if not apis:
                try:
                    api = self.api_manager.get_read_api()
                    if api:
                        apis = [api]
                except Exception:
                    apis = []
            if not apis:
                return
            
            # 关键优化：启动时（首次查询）强制使用全量查询，避免逐个币对查询
            # 只有在运行中补拉新币对时才使用按symbol查询
            first_fetch = not hasattr(self, '_orders_first_fetch_done')
            
            # 若指定target_symbols：优先对缺失币对按symbol补拉，避免全量列表被截断导致新币对漏单
            # 但启动时必须全量查询，确保数据与交易所同步
            use_symbol_fetch = False
            syms = []
            try:
                if isinstance(target_symbols, set) and target_symbols and not first_fetch:
                    syms = sorted([str(s).upper().strip() for s in target_symbols if s])
                    if syms:
                        use_symbol_fetch = True
            except Exception:
                use_symbol_fetch = False
                syms = []
            
            # 启动时强制全量查询
            if first_fetch and self.logger:
                try:
                    self.logger.log(f"🚀 启动时批量获取所有委托数据（全量查询）")
                except Exception:
                    pass

            open_orders = []
            algo_orders = []

            if use_symbol_fetch:
                # 限频：每次只补拉少量币对，避免瞬间触发风控
                try:
                    now2 = time.time()
                    if (not force) and (now2 - float(self._last_orders_symbol_fetch_ts or 0.0) < float(self._orders_symbol_fetch_cooldown or 1.2)):
                        return
                    self._last_orders_symbol_fetch_ts = now2
                except Exception:
                    pass

                try:
                    syms = syms[:8]
                except Exception:
                    pass

                checked_symbols = set([str(s).upper().strip() for s in (syms or []) if s])

                def _has_relevant_from_open_orders(lst: list) -> bool:
                    try:
                        if not isinstance(lst, list) or not lst:
                            return False
                        for it in lst:
                            if not isinstance(it, dict):
                                continue
                            t = str(it.get('type') or '').upper()
                            # openOrders 里：STOP/TAKE_PROFIT/TRAILING_STOP_MARKET 等
                            if ('STOP' in t) or ('TAKE_PROFIT' in t) or ('TRAIL' in t):
                                return True
                    except Exception:
                        return False
                    return False

                def _has_relevant_from_algo_orders(lst: list) -> bool:
                    try:
                        if not isinstance(lst, list) or not lst:
                            return False
                        for it in lst:
                            if not isinstance(it, dict):
                                continue
                            t = str(it.get('orderType') or it.get('type') or it.get('algoType') or it.get('algoGroup') or '').upper()
                            if ('STOP' in t) or ('TAKE_PROFIT' in t) or ('TRAIL' in t) or ('CONDITIONAL' in t):
                                return True
                    except Exception:
                        return False
                    return False

                for s in syms:
                    oo_cnt = 0
                    ao_cnt = 0
                    had_error = False
                    # 对每个symbol：遍历所有API查询，一旦某个API查到该symbol订单则停止（避免放大请求量）
                    found_stop = False
                    found_tp = False
                    found_trail = False
                    
                    # 优化：先快速检查第一个API，如果已有跟踪和止损就跳过，避免UI假死
                    skip_symbol = False
                    try:
                        if apis:
                            first_api = apis[0]
                            key0, secret0 = first_api
                            
                            # 快速检查openAlgoOrders
                            ao_check = signed_get("/fapi/v1/openAlgoOrders", {"symbol": s}, key=key0, secret=secret0)
                            if isinstance(ao_check, dict) and 'orders' in ao_check:
                                ao_list_check = ao_check.get('orders', [])
                            else:
                                ao_list_check = ao_check if isinstance(ao_check, list) else []
                            
                            has_trail_check = False
                            has_stop_check = False
                            for it in (ao_list_check or []):
                                if not isinstance(it, dict):
                                    continue
                                t = str(it.get('orderType') or it.get('type') or it.get('algoType') or '').upper()
                                if 'TRAIL' in t:
                                    has_trail_check = True
                                if ('STOP' in t or 'CONDITIONAL' in t) and 'TRAIL' not in t:
                                    has_stop_check = True
                            
                            # 如果跟踪和止损都有，直接跳过这个币种
                            if has_trail_check and has_stop_check:
                                skip_symbol = True
                                if self.logger:
                                    try:
                                        self.logger.log(f"✅ {s} 已有跟踪和止损，跳过拉取")
                                    except Exception:
                                        pass
                    except Exception:
                        pass
                    
                    if skip_symbol:
                        continue
                    
                    for (key, secret) in (apis or []):
                        if found_stop and found_trail:
                            break
                        try:
                            oo = signed_get("/fapi/v1/openOrders", {"symbol": s}, key=key, secret=secret)
                            if isinstance(oo, dict) and (oo.get('code') is not None or oo.get('msg') is not None):
                                had_error = True
                                if self.logger:
                                    try:
                                        self.logger.log(f"⚠️ openOrders(symbol) 返回错误: symbol={s} code={oo.get('code')} msg={oo.get('msg')}")
                                    except Exception:
                                        pass
                            elif isinstance(oo, list) and oo:
                                oo_cnt += len(oo)
                                open_orders.extend(list(oo))
                                try:
                                    for it in (oo or []):
                                        if not isinstance(it, dict):
                                            continue
                                        t = str(it.get('type') or '').upper()
                                        if 'TRAIL' in t:
                                            found_trail = True
                                        if 'TAKE_PROFIT' in t:
                                            found_tp = True
                                        if 'STOP' in t and 'TRAIL' not in t:
                                            found_stop = True
                                except Exception:
                                    pass
                        except Exception:
                            pass

                        try:
                            ao = signed_get("/fapi/v1/openAlgoOrders", {"symbol": s}, key=key, secret=secret)
                            if isinstance(ao, dict) and (ao.get('code') is not None or ao.get('msg') is not None) and ('orders' not in ao):
                                had_error = True
                                if self.logger:
                                    try:
                                        self.logger.log(f"⚠️ openAlgoOrders(symbol) 返回错误: symbol={s} code={ao.get('code')} msg={ao.get('msg')}")
                                    except Exception:
                                        pass
                            else:
                                if isinstance(ao, dict) and 'orders' in ao:
                                    ao_list = ao.get('orders', [])
                                else:
                                    ao_list = ao
                                if isinstance(ao_list, list) and ao_list:
                                    ao_cnt += len(ao_list)
                                    algo_orders.extend(list(ao_list))
                                    try:
                                        for it in (ao_list or []):
                                            if not isinstance(it, dict):
                                                continue
                                            t = str(it.get('orderType') or it.get('type') or it.get('algoType') or it.get('algoGroup') or '').upper()
                                            if 'TRAIL' in t:
                                                found_trail = True
                                            if 'TAKE_PROFIT' in t:
                                                found_tp = True
                                            if ('STOP' in t or 'CONDITIONAL' in t) and 'TRAIL' not in t:
                                                found_stop = True
                                    except Exception:
                                        pass
                        except Exception:
                            pass

                    # 关键可观测性：缺失symbol触发补拉时，输出本次补拉结果数量
                    try:
                        if self.logger:
                            self.logger.log(f"🧾 补拉订单: symbol={s} openOrders={oo_cnt} openAlgoOrders={ao_cnt}")
                    except Exception:
                        pass

                    # 若按symbol补拉疑似无效（接口报错/返回空），回退到全量拉取一次，避免新增币对永远命中不到
                    try:
                        # 大量币对启动时禁止全量回退（会导致启动卡死/耗时1分钟）
                        try:
                            can_fallback = bool(len(checked_symbols or set()) <= 2)
                        except Exception:
                            can_fallback = False
                        if can_fallback and (had_error or (oo_cnt == 0 and ao_cnt == 0)) and not getattr(self, '_orders_symbol_fallback_once', False):
                            self._orders_symbol_fallback_once = True
                            if self.logger:
                                try:
                                    self.logger.log(f"🔁 按symbol补拉无效，回退全量拉取 openOrders/openAlgoOrders (trigger symbol={s})")
                                except Exception:
                                    pass

                            try:
                                open_orders2 = signed_get("/fapi/v1/openOrders", {}, key=key, secret=secret)
                                if isinstance(open_orders2, list):
                                    open_orders.extend(list(open_orders2))
                            except Exception:
                                pass
                            try:
                                algo_result2 = signed_get("/fapi/v1/openAlgoOrders", {}, key=key, secret=secret)
                                if isinstance(algo_result2, dict) and 'orders' in algo_result2:
                                    algo_orders2 = algo_result2.get('orders', [])
                                else:
                                    algo_orders2 = algo_result2
                                if isinstance(algo_orders2, list):
                                    algo_orders.extend(list(algo_orders2))
                            except Exception:
                                pass
                    except Exception:
                        pass
            else:
                # 兜底：全量拉取（启动时或无target_symbols时）
                try:
                    # 全量拉取仍使用 read_api（避免对全部API全量拉取导致风控/卡顿）
                    api0 = None
                    try:
                        api0 = self.api_manager.get_read_api() if hasattr(self.api_manager, 'get_read_api') else None
                    except Exception:
                        api0 = None
                    if not api0 and apis:
                        api0 = apis[0]
                    if not api0:
                        return
                    key, secret = api0

                    open_orders = signed_get("/fapi/v1/openOrders", {}, key=key, secret=secret)
                    if not isinstance(open_orders, list):
                        open_orders = []
                    
                    # 启动时输出查询结果
                    if first_fetch and self.logger:
                        try:
                            self.logger.log(f"📊 全量查询 openOrders: {len(open_orders)} 个订单")
                        except Exception:
                            pass
                except Exception as e:
                    if self.logger:
                        self.logger.log(f"获取普通挂单失败: {e}")
                    open_orders = []

                try:
                    algo_result = signed_get("/fapi/v1/openAlgoOrders", {}, key=key, secret=secret)
                    if isinstance(algo_result, dict) and 'orders' in algo_result:
                        algo_orders = algo_result.get('orders', [])
                    elif isinstance(algo_result, list):
                        algo_orders = algo_result
                    
                    # 启动时输出查询结果
                    if first_fetch and self.logger:
                        try:
                            self.logger.log(f"📊 全量查询 openAlgoOrders: {len(algo_orders)} 个算法订单")
                        except Exception:
                            pass
                except Exception:
                    algo_orders = []

            # 本轮订单快照已覆盖的symbol：用于DB清理脏字段
            # 关键修复：只有真正查询过API的symbol才标记为checked
            # 避免全量查询时错误地将所有symbol标记为checked，导致清空数据库中的委托数据
            try:
                if use_symbol_fetch:
                    # 按symbol查询：只标记查询过的symbol
                    checked_symbols = set([str(s).upper().strip() for s in (syms or []) if s])
                else:
                    # 全量查询：只有真正执行了API调用才标记
                    # 如果open_orders和algo_orders都为空，说明API调用失败或返回空，不应该标记为checked
                    if open_orders or algo_orders:
                        # 从实际返回的订单中提取symbol，而不是从positions_list
                        checked_symbols = set()
                        for o in (open_orders or []):
                            if isinstance(o, dict) and o.get('symbol'):
                                checked_symbols.add(str(o.get('symbol')).upper().strip())
                        for o in (algo_orders or []):
                            if isinstance(o, dict) and o.get('symbol'):
                                checked_symbols.add(str(o.get('symbol')).upper().strip())
                    else:
                        # API返回空，不标记任何symbol为checked
                        checked_symbols = set()
            except Exception:
                checked_symbols = set()
            
            # 按 (symbol, positionSide) 分组
            orders_by_pos = {}
            
            # 调试日志：输出VETUSDT和ENAUSDT的订单原始数据
            try:
                debug_symbols = {'VETUSDT', 'ENAUSDT'}
                for o in (open_orders or []):
                    if isinstance(o, dict) and str(o.get('symbol', '')).upper() in debug_symbols:
                        if self.logger:
                            import json
                            self.logger.log(f"🔍 {o.get('symbol')} openOrders: {json.dumps(o, ensure_ascii=False)}")
                for o in (algo_orders or []):
                    if isinstance(o, dict) and str(o.get('symbol', '')).upper() in debug_symbols:
                        if self.logger:
                            import json
                            self.logger.log(f"🔍 {o.get('symbol')} openAlgoOrders: {json.dumps(o, ensure_ascii=False)}")
            except Exception:
                pass
            
            for order in open_orders:
                symbol = order.get('symbol', '')
                pos_side = order.get('positionSide', '')
                if not pos_side:
                    pos_side = 'BOTH'
                pos_side = str(pos_side or '').upper().strip()
                order_type = (order.get('type', '') or '').upper()
                if symbol and pos_side:
                    k = (symbol, pos_side)
                    if k not in orders_by_pos:
                        orders_by_pos[k] = []
                    # 获取价格：先检查stopPrice是否有效，否则用price
                    stop_price = order.get('stopPrice', '')
                    limit_price = order.get('price', '')
                    try:
                        stop_price_val = float(stop_price) if stop_price else 0
                    except:
                        stop_price_val = 0
                    try:
                        limit_price_val = float(limit_price) if limit_price else 0
                    except:
                        limit_price_val = 0
                    
                    # 优先使用有效的stopPrice，否则用price
                    if stop_price_val > 0:
                        price = stop_price
                    elif limit_price_val > 0:
                        price = limit_price
                    else:
                        price = ''
                    
                    orders_by_pos[k].append({
                        'type': order_type,
                        'side': order.get('side', ''),
                        'price': price,
                        'qty': order.get('origQty', ''),
                    })
            
            for order in algo_orders:
                symbol = order.get('symbol', '')
                pos_side = order.get('positionSide', '')
                if not pos_side:
                    pos_side = 'BOTH'
                pos_side = str(pos_side or '').upper().strip()
                # 算法订单用 orderType 字段
                algo_type = order.get('orderType') or order.get('type', '')
                algo_group = order.get('algoType') or order.get('algoGroup') or ''
                try:
                    t0 = str(algo_type or '').upper().strip()
                except Exception:
                    t0 = ''
                try:
                    g0 = str(algo_group or '').upper().strip()
                except Exception:
                    g0 = ''

                # 归一化：条件委托单常见表现为 CONDITIONAL/CONDITIONAL_*，但本质是STOP/TP类
                # 为了在UI止损列可见，这里把 CONDITIONAL 统一视为 STOP（非跟踪的前提下）
                t_norm = t0
                if (not t_norm) and g0:
                    t_norm = g0
                if 'CONDITIONAL' in (t_norm or '') and 'TRAILING' not in (t_norm or ''):
                    t_norm = 'STOP_MARKET'

                algo_type = t_norm
                if symbol and pos_side:
                    k = (symbol, pos_side)
                    if k not in orders_by_pos:
                        orders_by_pos[k] = []
                    # 价格优先级：activatePrice > triggerPrice > stopPrice > price
                    price = ''
                    for price_field in ['activatePrice', 'triggerPrice', 'stopPrice', 'price']:
                        val = order.get(price_field, '')
                        try:
                            if val and float(val) > 0:
                                price = val
                                break
                        except Exception:
                            pass

                    # 跟踪委托：额外保留 activate/trigger，用于UI判断“已激活/未激活”
                    ap = order.get('activatePrice') or order.get('activationPrice') or ''
                    tp = order.get('triggerPrice') or ''
                    try:
                        ap = ap if (ap and float(ap) > 0) else ''
                    except Exception:
                        ap = str(ap) if ap else ''
                    try:
                        tp = tp if (tp and float(tp) > 0) else ''
                    except Exception:
                        tp = str(tp) if tp else ''
                    orders_by_pos[k].append({
                        'type': algo_type,
                        'raw_type': (t0 or g0),
                        'side': order.get('side', ''),
                        'price': price,
                        'activate_price': ap,
                        'trigger_price': tp,
                        'qty': order.get('origQty') or order.get('quantity', ''),
                    })
            
            # 合并进缓存：按symbol覆盖（避免只补拉某些symbol导致旧缓存被清空）
            try:
                merged_cache = self._orders_cache.copy() if isinstance(self._orders_cache, dict) else {}
            except Exception:
                merged_cache = {}
            try:
                # 对“本轮已校验的symbol”，先清理旧缓存（避免历史残留导致误判已有止损/止盈/跟踪）
                try:
                    if checked_symbols and isinstance(checked_symbols, set) and merged_cache:
                        to_del = []
                        for k0 in list(merged_cache.keys()):
                            try:
                                if not isinstance(k0, tuple) or len(k0) < 1:
                                    continue
                                s0 = str(k0[0] or '').upper().strip()
                                if s0 and s0 in checked_symbols:
                                    to_del.append(k0)
                            except Exception:
                                continue
                        for k0 in to_del:
                            merged_cache.pop(k0, None)
                except Exception:
                    pass

                for k, v in (orders_by_pos or {}).items():
                    merged_cache[k] = v
            except Exception:
                merged_cache = orders_by_pos
            self._orders_cache = merged_cache
            try:
                self._orders_cache_time = now_ts
            except Exception:
                self._orders_cache_time = time.time()

            try:
                self._orders_cache_symbols = set([str(k[0]).upper() for k in (self._orders_cache or {}).keys() if isinstance(k, tuple) and len(k) >= 1 and k[0]])
            except Exception:
                self._orders_cache_symbols = set()
            
            # 合并到持仓数据
            for pos in positions_list:
                if not isinstance(pos, dict):
                    continue

                symbol = pos.get('symbol', '')
                pos_side = pos.get('position_side', '')
                if not pos_side:
                    pos_side = pos.get('positionSide', '')
                pos_side = str(pos_side or '').upper().strip()

                k = (symbol, pos_side)
                orders = (self._orders_cache or {}).get(k, [])
                if not orders:
                    orders = (self._orders_cache or {}).get((symbol, 'BOTH'), [])

                # 标记：本轮是否对该symbol做了订单快照（用于DB清理撤单后的旧字段）
                try:
                    sym_u = str(symbol or '').upper().strip()
                    checked = 1 if (sym_u and sym_u in (checked_symbols or set())) else 0
                except Exception:
                    checked = 0

                # 分别提取跟踪、止损、止盈价格
                trailing_price = ''
                trailing_detail = ''
                trailing_activation_price = ''
                trailing_trigger_price = ''
                stop_loss_price = ''
                stop_loss_detail = ''
                take_profit_price = ''
                take_profit_detail = ''

                for o in (orders or []):
                    if not isinstance(o, dict):
                        continue
                    t = str(o.get('type', '') or '').upper()
                    rt = str(o.get('raw_type', '') or '').upper()
                    t2 = rt or t
                    price = o.get('price', '')

                    # 格式化价格
                    try:
                        price_val = float(price) if price else 0
                        if price_val > 0:
                            price_str = f"{price_val:.4g}"
                        else:
                            price_str = ''
                    except Exception:
                        price_str = str(price) if price else ''

                    detail = f"{t2} {o.get('side')} 价格:{price} 数量:{o.get('qty')}"

                    if 'TRAILING' in t2 or 'TRAIL' in t2:
                        trailing_price = price_str
                        try:
                            ap2 = o.get('activate_price') or ''
                            tp2 = o.get('trigger_price') or ''
                        except Exception:
                            ap2 = tp2 = ''
                        trailing_activation_price = str(ap2 or '').strip()
                        trailing_trigger_price = str(tp2 or '').strip()
                        if trailing_activation_price or trailing_trigger_price:
                            trailing_detail = f"{detail} activatePrice:{trailing_activation_price} triggerPrice:{trailing_trigger_price}".strip()
                        else:
                            trailing_detail = detail
                        continue

                    # 兼容：条件委托/止损止盈类型在不同接口返回字段不一致。
                    # 修复：优先使用订单类型关键字，而不是仅依赖价格高低判断
                    is_tp_kw = ('TAKE_PROFIT' in t2)
                    is_stop_kw = ('STOP' in t2) or ('CONDITIONAL' in t2)
                    
                    # 关键修复：优先根据订单类型关键字判断
                    # 只有在类型不明确时，才使用价格高低作为辅助判断
                    decided = None
                    
                    if is_stop_kw and not is_tp_kw:
                        # 明确是STOP类型，直接判断为止损
                        decided = 'SL'
                    elif is_tp_kw and not is_stop_kw:
                        # 明确是TAKE_PROFIT类型，直接判断为止盈
                        decided = 'TP'
                    elif is_stop_kw and is_tp_kw:
                        # 同时包含两个关键字，使用价格判断
                        try:
                            entry0 = safe_float(pos.get('entry_price', 0) or pos.get('entryPrice', 0) or 0)
                            trig0 = safe_float(price or 0)
                            if entry0 > 0 and trig0 > 0:
                                if pos_side == 'LONG':
                                    decided = 'TP' if trig0 > entry0 else 'SL'
                                elif pos_side == 'SHORT':
                                    decided = 'TP' if trig0 < entry0 else 'SL'
                        except Exception:
                            pass

                    if decided == 'SL':
                        stop_loss_price = price_str
                        stop_loss_detail = detail
                    elif decided == 'TP':
                        take_profit_price = price_str
                        take_profit_detail = detail
                    elif t2 == 'LIMIT':
                        take_profit_price = price_str
                        take_profit_detail = detail

                pos['trailing_price'] = trailing_price
                pos['trailing_detail'] = trailing_detail
                pos['trailing_activation_price'] = trailing_activation_price
                pos['trailing_trigger_price'] = trailing_trigger_price
                pos['stop_loss_price'] = stop_loss_price
                pos['stop_loss_detail'] = stop_loss_detail
                pos['take_profit_price'] = take_profit_price
                pos['take_profit_detail'] = take_profit_detail

                # checked=1 代表：本轮已校验订单快照；若价格为空则允许DB清空旧值
                try:
                    pos['_trailing_checked'] = int(checked)
                    pos['_stop_loss_checked'] = int(checked)
                    pos['_take_profit_checked'] = int(checked)
                except Exception:
                    pass
            
            # 设置首次查询完成标志
            if first_fetch:
                self._orders_first_fetch_done = True
                if self.logger:
                    try:
                        self.logger.log(f"✅ 首次委托查询完成，后续使用60秒缓存机制")
                    except Exception:
                        pass
        except Exception as e:
            if self.logger:
                try:
                    self.logger.log(f"获取委托单信息失败: {e}")
                except Exception:
                    pass
    
    def force_refresh_orders_for_symbol(self, symbol: str):
        """
        强制刷新特定币对的委托数据
        用于解决委托显示不稳定的问题（如VETUSDT止损已挂但不显示）
        """
        try:
            sym = str(symbol or '').upper().strip()
            if not sym:
                return
            
            # 清空该币对的缓存
            try:
                if hasattr(self, '_orders_cache') and isinstance(self._orders_cache, dict):
                    self._orders_cache.pop(sym, None)
            except Exception:
                pass
            
            # 强制触发一次委托查询
            try:
                positions_list = getattr(self, '_positions_list_cache', None) or []
                self._fetch_and_merge_orders(positions_list, force=True, target_symbols=set([sym]))
            except Exception:
                pass
            
            # 触发持仓更新
            try:
                self.position_list_updated.emit(list(getattr(self, '_positions_list_cache', None) or []))
            except Exception:
                pass
        except Exception as e:
            if self.logger:
                try:
                    self.logger.log(f"强制刷新委托失败: {e}")
                except Exception:
                    pass
