# -*- coding: utf-8 -*-
"""
数据库管理器 - 管理SQLite数据库，用于存储日志和历史记录
"""

import os
import sqlite3
from datetime import datetime
from typing import List, Dict, Optional
import json


class DatabaseManager:
    """管理SQLite数据库，用于存储日志和历史记录"""
    
    def __init__(self, db_file: str = "trading_logs.db"):
        self.db_file = db_file
        self.init_database()
    
    def init_database(self):
        """初始化数据库"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            # 创建订单日志表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS order_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    log_type TEXT,
                    symbol TEXT,
                    action TEXT,
                    leverage INTEGER,
                    capital REAL,
                    quantity REAL,
                    price REAL,
                    order_id TEXT,
                    status TEXT,
                    message TEXT
                )
            ''')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS trade_cycles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL,
                    api_fingerprint TEXT NOT NULL,
                    cycle_id INTEGER NOT NULL,
                    origin TEXT,
                    leverage INTEGER,
                    capital_u REAL,
                    start_ts DATETIME,
                    long_qty REAL,
                    long_entry_price REAL,
                    short_qty REAL,
                    short_entry_price REAL,
                    first_leg_close_ts DATETIME,
                    first_leg_close_side TEXT,
                    first_leg_close_price REAL,
                    first_leg_close_order_id TEXT,
                    second_leg_close_ts DATETIME,
                    second_leg_close_side TEXT,
                    second_leg_close_price REAL,
                    second_leg_close_order_id TEXT,
                    second_leg_realized_pnl REAL,
                    planned_trailing_price REAL,
                    planned_stop_loss_price REAL,
                    is_auto_close INTEGER DEFAULT 0,
                    close_reason TEXT,
                    final_close_ts DATETIME,
                    realized_pnl REAL,
                    commission_fee REAL,
                    funding_fee REAL,
                    final_pnl REAL,
                    window_start_ms INTEGER,
                    window_end_ms INTEGER,
                    extra_json TEXT,
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE(symbol, api_fingerprint, cycle_id)
                )
            ''')

            # 兼容旧库：为 trade_cycles 表添加新字段
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN second_leg_close_ts DATETIME')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN second_leg_close_side TEXT')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN second_leg_close_price REAL')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN second_leg_close_order_id TEXT')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN second_leg_realized_pnl REAL')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN planned_trailing_price REAL')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN planned_stop_loss_price REAL')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN is_auto_close INTEGER DEFAULT 0')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN close_reason TEXT')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE trade_cycles ADD COLUMN initial_spread REAL')
            except Exception:
                pass

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS trade_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    symbol TEXT,
                    api_fingerprint TEXT,
                    cycle_id INTEGER,
                    event_type TEXT,
                    position_side TEXT,
                    qty REAL,
                    price REAL,
                    order_id TEXT,
                    is_auto INTEGER DEFAULT 0,
                    message TEXT,
                    extra_json TEXT
                )
            ''')
            
            # 创建业务成功事件表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS biz_event_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    event_type TEXT,
                    symbol TEXT,
                    position_side TEXT,
                    order_id TEXT,
                    realized_pnl REAL,
                    fee REAL,
                    funding REAL,
                    message TEXT,
                    extra_json TEXT
                )
            ''')
            
            # 创建双腿汇总表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS pair_trade_summary (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    symbol TEXT,
                    net_pnl REAL,
                    total_fee REAL,
                    total_funding REAL,
                    legs_closed INTEGER DEFAULT 0,
                    message TEXT,
                    extra_json TEXT
                )
            ''')
            
            # 创建系统日志表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS system_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    log_level TEXT,
                    component TEXT,
                    message TEXT
                )
            ''')
            
            # 创建持仓历史表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS position_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
                    symbol TEXT,
                    side TEXT,
                    amount REAL,
                    entry_price REAL,
                    close_price REAL,
                    pnl REAL,
                    leverage INTEGER,
                    action TEXT
                )
            ''')
            
            # 创建策略配置表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS strategy_config (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    config_name TEXT UNIQUE,
                    config_data TEXT,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS current_positions (
                    symbol TEXT NOT NULL,
                    position_side TEXT NOT NULL,
                    amount REAL,
                    entry_price REAL,
                    mark_price REAL,
                    pnl REAL,
                    leverage INTEGER,
                    liquidation_price REAL,
                    margin_type TEXT,
                    trailing_price TEXT,
                    trailing_detail TEXT,
                    stop_loss_price TEXT,
                    stop_loss_detail TEXT,
                    take_profit_price TEXT,
                    take_profit_detail TEXT,
                    trailing_checked INTEGER DEFAULT 0,
                    stop_loss_checked INTEGER DEFAULT 0,
                    take_profit_checked INTEGER DEFAULT 0,
                    raw_json TEXT,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(symbol, position_side)
                )
            ''')

            # 兼容旧库：若列不存在则补列
            try:
                cursor.execute('ALTER TABLE current_positions ADD COLUMN trailing_checked INTEGER DEFAULT 0')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE current_positions ADD COLUMN stop_loss_checked INTEGER DEFAULT 0')
            except Exception:
                pass
            try:
                cursor.execute('ALTER TABLE current_positions ADD COLUMN take_profit_checked INTEGER DEFAULT 0')
            except Exception:
                pass
            
            # 创建自动下单固定币种清单表
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS auto_order_symbols (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL UNIQUE,
                    enabled INTEGER DEFAULT 1,
                    added_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    note TEXT
                )
            ''')

            cursor.execute('''
                CREATE TABLE IF NOT EXISTS oneu_rebalance_symbols (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    symbol TEXT NOT NULL UNIQUE,
                    enabled INTEGER DEFAULT 1,
                    added_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            
            conn.commit()
            conn.close()
            
        except Exception as e:
            print(f"初始化数据库失败: {e}")

    def _now_iso(self) -> str:
        try:
            return datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        except Exception:
            return datetime.now().isoformat()

    def create_trade_cycle(self, *, symbol: str, api_fingerprint: str, origin: str = '', leverage: int = None, capital_u: float = None,
                           start_ts: str = None, extra: dict = None) -> Optional[int]:
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            if not sym or not fp:
                return None
            now = str(start_ts or self._now_iso())

            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('SELECT COALESCE(MAX(cycle_id), 0) FROM trade_cycles WHERE symbol=? AND api_fingerprint=?', (sym, fp))
            row = cursor.fetchone()
            try:
                next_id = int((row[0] if row else 0) or 0) + 1
            except Exception:
                next_id = 1
            try:
                extra_json = json.dumps(extra, ensure_ascii=False) if isinstance(extra, dict) else None
            except Exception:
                extra_json = None

            cursor.execute('''
                INSERT INTO trade_cycles (
                    symbol, api_fingerprint, cycle_id, origin, leverage, capital_u, start_ts,
                    extra_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                sym,
                fp,
                int(next_id),
                str(origin or ''),
                int(leverage or 0) if leverage is not None else None,
                float(capital_u) if capital_u is not None else None,
                now,
                extra_json,
                self._now_iso(),
            ))
            conn.commit()
            conn.close()
            return int(next_id)
        except Exception as e:
            try:
                print(f"create_trade_cycle失败: {e}")
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
            return None

    def get_active_trade_cycle_id(self, *, symbol: str, api_fingerprint: str) -> Optional[int]:
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            if not sym or not fp:
                return None
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                SELECT cycle_id
                FROM trade_cycles
                WHERE symbol=? AND api_fingerprint=? AND (final_close_ts IS NULL OR final_close_ts='')
                ORDER BY cycle_id DESC
                LIMIT 1
            ''', (sym, fp))
            row = cursor.fetchone()
            conn.close()
            if not row:
                return None
            try:
                return int(row[0])
            except Exception:
                return None
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            return None

    def update_trade_cycle_open_legs(self, *, symbol: str, api_fingerprint: str, cycle_id: int,
                                    long_qty: float = None, long_entry_price: float = None,
                                    short_qty: float = None, short_entry_price: float = None,
                                    initial_spread: float = None) -> bool:
        conn = None
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            cid = int(cycle_id or 0)
            if not sym or not fp or cid <= 0:
                return False

            sets = []
            args = []
            if long_qty is not None:
                sets.append('long_qty=?')
                args.append(float(long_qty))
            if long_entry_price is not None:
                sets.append('long_entry_price=?')
                args.append(float(long_entry_price))
            if short_qty is not None:
                sets.append('short_qty=?')
                args.append(float(short_qty))
            if short_entry_price is not None:
                sets.append('short_entry_price=?')
                args.append(float(short_entry_price))
            if initial_spread is not None:
                sets.append('initial_spread=?')
                args.append(float(initial_spread))
            if not sets:
                return False
            sets.append('updated_at=?')
            args.append(self._now_iso())
            args.extend([sym, fp, cid])

            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute(f"UPDATE trade_cycles SET {', '.join(sets)} WHERE symbol=? AND api_fingerprint=? AND cycle_id=?", args)
            conn.commit()
            conn.close()
            return True
        except Exception:
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass
            return False

    def _cutoff_ts_days_ago(self, days: int) -> str:
        try:
            d = int(days or 0)
        except Exception:
            d = 0
        if d <= 0:
            d = 0
        try:
            from datetime import timedelta
            return (datetime.now() - timedelta(days=int(d))).strftime('%Y-%m-%d %H:%M:%S')
        except Exception:
            return datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    def purge_stats_older_than_days(self, keep_days: int) -> Dict:
        try:
            d = int(keep_days or 0)
        except Exception:
            d = 0
        if d <= 0:
            return {'ok': False, 'error': 'keep_days must be > 0'}

        cutoff = self._cutoff_ts_days_ago(int(d))
        conn = None
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()

            counts = {}

            cursor.execute('SELECT COUNT(1) FROM trade_cycles WHERE (created_at IS NOT NULL AND created_at<>"") AND created_at < ?', (cutoff,))
            counts['trade_cycles'] = int((cursor.fetchone() or [0])[0] or 0)
            cursor.execute('DELETE FROM trade_cycles WHERE (created_at IS NOT NULL AND created_at<>"") AND created_at < ?', (cutoff,))

            cursor.execute('SELECT COUNT(1) FROM trade_events WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))
            counts['trade_events'] = int((cursor.fetchone() or [0])[0] or 0)
            cursor.execute('DELETE FROM trade_events WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))

            cursor.execute('SELECT COUNT(1) FROM biz_event_logs WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))
            counts['biz_event_logs'] = int((cursor.fetchone() or [0])[0] or 0)
            cursor.execute('DELETE FROM biz_event_logs WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))

            cursor.execute('SELECT COUNT(1) FROM pair_trade_summary WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))
            counts['pair_trade_summary'] = int((cursor.fetchone() or [0])[0] or 0)
            cursor.execute('DELETE FROM pair_trade_summary WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))

            cursor.execute('SELECT COUNT(1) FROM order_logs WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))
            counts['order_logs'] = int((cursor.fetchone() or [0])[0] or 0)
            cursor.execute('DELETE FROM order_logs WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))

            cursor.execute('SELECT COUNT(1) FROM system_logs WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))
            counts['system_logs'] = int((cursor.fetchone() or [0])[0] or 0)
            cursor.execute('DELETE FROM system_logs WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))

            cursor.execute('SELECT COUNT(1) FROM position_history WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))
            counts['position_history'] = int((cursor.fetchone() or [0])[0] or 0)
            cursor.execute('DELETE FROM position_history WHERE (timestamp IS NOT NULL AND timestamp<>"") AND timestamp < ?', (cutoff,))

            conn.commit()
            conn.close()
            return {'ok': True, 'cutoff': cutoff, 'deleted': counts}
        except Exception as e:
            try:
                if conn is not None:
                    conn.rollback()
            except Exception:
                pass
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass
            return {'ok': False, 'error': str(e)}

    def clear_all_stats(self) -> Dict:
        conn = None
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()

            counts = {}
            for tbl in ('trade_cycles', 'trade_events', 'biz_event_logs', 'pair_trade_summary', 'order_logs', 'system_logs', 'position_history'):
                try:
                    cursor.execute(f'SELECT COUNT(1) FROM {tbl}')
                    counts[tbl] = int((cursor.fetchone() or [0])[0] or 0)
                except Exception:
                    counts[tbl] = 0
                try:
                    cursor.execute(f'DELETE FROM {tbl}')
                except Exception:
                    pass

            conn.commit()
            conn.close()
            return {'ok': True, 'deleted': counts}
        except Exception as e:
            try:
                if conn is not None:
                    conn.rollback()
            except Exception:
                pass
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass
            return {'ok': False, 'error': str(e)}

    def update_trade_cycle_first_leg_close(self, *, symbol: str, api_fingerprint: str, cycle_id: int,
                                          close_ts: str, close_side: str, close_price: float = None,
                                          order_id: str = '') -> bool:
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            cid = int(cycle_id or 0)
            if not sym or not fp or cid <= 0:
                return False
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE trade_cycles
                SET first_leg_close_ts=?, first_leg_close_side=?, first_leg_close_price=?, first_leg_close_order_id=?, updated_at=?
                WHERE symbol=? AND api_fingerprint=? AND cycle_id=?
                  AND (first_leg_close_ts IS NULL OR first_leg_close_ts='')
            ''', (
                str(close_ts or self._now_iso()),
                str(close_side or '').upper().strip(),
                float(close_price) if close_price is not None else None,
                str(order_id or ''),
                self._now_iso(),
                sym,
                fp,
                cid,
            ))
            conn.commit()
            conn.close()
            return True
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            return False

    def update_trade_cycle_first_leg_close_price_if_missing(self, *, symbol: str, api_fingerprint: str, cycle_id: int,
                                                          close_price: float, order_id: str = '') -> bool:
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            cid = int(cycle_id or 0)
            if not sym or not fp or cid <= 0:
                return False
            try:
                px = float(close_price or 0)
            except Exception:
                px = 0.0
            if px <= 0:
                return False

            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE trade_cycles
                SET first_leg_close_price=?, first_leg_close_order_id=CASE WHEN ?<>'' THEN ? ELSE first_leg_close_order_id END, updated_at=?
                WHERE symbol=? AND api_fingerprint=? AND cycle_id=?
                  AND (first_leg_close_price IS NULL OR first_leg_close_price=0)
            ''', (
                float(px),
                str(order_id or ''),
                str(order_id or ''),
                self._now_iso(),
                sym,
                fp,
                cid,
            ))
            conn.commit()
            conn.close()
            return True
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            return False

    def finalize_trade_cycle(self, *, symbol: str, api_fingerprint: str, cycle_id: int,
                            final_close_ts: str, realized_pnl: float, commission_fee: float, funding_fee: float,
                            window_start_ms: int = None, window_end_ms: int = None, extra: dict = None) -> bool:
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            cid = int(cycle_id or 0)
            if not sym or not fp or cid <= 0:
                return False
            try:
                final_pnl = float(realized_pnl or 0) - float(commission_fee or 0) - float(funding_fee or 0)
            except Exception:
                final_pnl = None
            try:
                extra_json = json.dumps(extra, ensure_ascii=False) if isinstance(extra, dict) else None
            except Exception:
                extra_json = None
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE trade_cycles
                SET final_close_ts=?, realized_pnl=?, commission_fee=?, funding_fee=?, final_pnl=?,
                    window_start_ms=?, window_end_ms=?, extra_json=?, updated_at=?
                WHERE symbol=? AND api_fingerprint=? AND cycle_id=?
            ''', (
                str(final_close_ts or self._now_iso()),
                float(realized_pnl or 0),
                float(commission_fee or 0),
                float(funding_fee or 0),
                float(final_pnl) if final_pnl is not None else None,
                int(window_start_ms) if window_start_ms is not None else None,
                int(window_end_ms) if window_end_ms is not None else None,
                extra_json,
                self._now_iso(),
                sym,
                fp,
                cid,
            ))
            conn.commit()
            conn.close()
            return True
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            return False

    def insert_trade_event(self, *, symbol: str, api_fingerprint: str, cycle_id: int,
                           event_type: str, position_side: str = '', qty: float = None, price: float = None,
                           order_id: str = '', is_auto: bool = False, message: str = '', extra: dict = None,
                           ts: str = None) -> bool:
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            if not sym or not fp:
                return False
            try:
                cid = int(cycle_id or 0)
            except Exception:
                cid = 0
            try:
                extra_json = json.dumps(extra, ensure_ascii=False) if isinstance(extra, dict) else None
            except Exception:
                extra_json = None
            t0 = str(ts or self._now_iso())
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                INSERT INTO trade_events (
                    timestamp, symbol, api_fingerprint, cycle_id, event_type, position_side,
                    qty, price, order_id, is_auto, message, extra_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                t0,
                sym,
                fp,
                int(cid),
                str(event_type or '').strip(),
                str(position_side or '').upper().strip(),
                float(qty) if qty is not None else None,
                float(price) if price is not None else None,
                str(order_id or ''),
                1 if bool(is_auto) else 0,
                str(message or ''),
                extra_json,
            ))
            conn.commit()
            conn.close()
            return True
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            return False

    def query_trade_cycles(self, start_date: str = None, end_date: str = None, symbol: str = None, limit: int = 2000) -> List:
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            query = "SELECT * FROM trade_cycles WHERE 1=1"
            params = []
            if start_date:
                query += " AND created_at >= ?"
                params.append(start_date)
            if end_date:
                query += " AND created_at <= ?"
                params.append(end_date)
            if symbol:
                query += " AND symbol LIKE ?"
                params.append(f"%{symbol}%")
            query += f" ORDER BY id DESC LIMIT {int(limit or 2000)}"
            cursor.execute(query, params)
            rows = cursor.fetchall() or []
            conn.close()
            return rows
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            return []

    def get_trade_cycle_row(self, *, symbol: str, api_fingerprint: str, cycle_id: int) -> Optional[Dict]:
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            cid = int(cycle_id or 0)
            if not sym or not fp or cid <= 0:
                return None
            conn = sqlite3.connect(self.db_file)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('''
                SELECT *
                FROM trade_cycles
                WHERE symbol=? AND api_fingerprint=? AND cycle_id=?
                LIMIT 1
            ''', (sym, fp, cid))
            row = cursor.fetchone()
            conn.close()
            if not row:
                return None
            try:
                return dict(row)
            except Exception:
                return None
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            return None

    def save_biz_event(self, event: Dict) -> bool:
        try:
            if not isinstance(event, dict):
                return False
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            try:
                extra_json = json.dumps(event.get('extra'), ensure_ascii=False) if event.get('extra') is not None else None
            except Exception:
                extra_json = None
            cursor.execute('''
                INSERT INTO biz_event_logs (
                    event_type, symbol, position_side, order_id,
                    realized_pnl, fee, funding, message, extra_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                str(event.get('event_type') or ''),
                str(event.get('symbol') or ''),
                str(event.get('position_side') or ''),
                str(event.get('order_id') or ''),
                event.get('realized_pnl'),
                event.get('fee'),
                event.get('funding'),
                str(event.get('message') or ''),
                extra_json,
            ))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            try:
                print(f"保存业务事件失败: {e}")
            except Exception:
                pass
            return False

    def query_biz_events(self, start_date: str = None, end_date: str = None,
                         symbol: str = None, event_type: str = None, limit: int = 2000) -> List:
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            query = "SELECT * FROM biz_event_logs WHERE 1=1"
            params = []
            if start_date:
                query += " AND timestamp >= ?"
                params.append(start_date)
            if end_date:
                query += " AND timestamp <= ?"
                params.append(end_date)
            if symbol:
                query += " AND symbol LIKE ?"
                params.append(f"%{symbol}%")
            if event_type:
                query += " AND event_type = ?"
                params.append(event_type)
            query += f" ORDER BY timestamp DESC LIMIT {int(limit or 2000)}"
            cursor.execute(query, params)
            results = cursor.fetchall()
            conn.close()
            return results
        except Exception as e:
            try:
                print(f"查询业务事件失败: {e}")
            except Exception:
                pass
            return []

    def upsert_pair_summary(self, summary: Dict) -> bool:
        try:
            if not isinstance(summary, dict):
                return False
            sym = str(summary.get('symbol') or '').upper().strip()
            if not sym:
                return False
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            try:
                extra_json = json.dumps(summary.get('extra'), ensure_ascii=False) if summary.get('extra') is not None else None
            except Exception:
                extra_json = None
            cursor.execute('''
                INSERT INTO pair_trade_summary (
                    symbol, net_pnl, total_fee, total_funding, legs_closed, message, extra_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ''', (
                sym,
                summary.get('net_pnl'),
                summary.get('total_fee'),
                summary.get('total_funding'),
                int(summary.get('legs_closed') or 0),
                str(summary.get('message') or ''),
                extra_json,
            ))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            try:
                print(f"保存汇总失败: {e}")
            except Exception:
                pass
            return False

    def query_pair_summaries(self, start_date: str = None, end_date: str = None,
                             symbol: str = None, limit: int = 2000) -> List:
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            query = "SELECT * FROM pair_trade_summary WHERE 1=1"
            params = []
            if start_date:
                query += " AND timestamp >= ?"
                params.append(start_date)
            if end_date:
                query += " AND timestamp <= ?"
                params.append(end_date)
            if symbol:
                query += " AND symbol LIKE ?"
                params.append(f"%{symbol}%")
            query += f" ORDER BY timestamp DESC LIMIT {int(limit or 2000)}"
            cursor.execute(query, params)
            results = cursor.fetchall()
            conn.close()
            return results
        except Exception as e:
            try:
                print(f"查询汇总失败: {e}")
            except Exception:
                pass
            return []

    def replace_current_positions(self, positions: List[Dict]) -> bool:
        """写入 current_positions 快照。

        策略：
        - 增量 UPSERT，不做全表清空（避免某一轮REST/WS缺字段把止损/止盈/跟踪清空）。
        - 对 stop_loss/take_profit/trailing 字段：若本轮为空，则保留DB旧值。
        - 对已不存在的持仓行：按最新快照删除，避免残留。
        """
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()

            now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            rows = []
            keep_keys = set()

            for p in (positions or []):
                if not isinstance(p, dict):
                    continue
                sym = str(p.get('symbol') or '').upper().strip()
                ps = str(p.get('position_side') or p.get('positionSide') or '').upper().strip()
                if not sym or ps not in ('LONG', 'SHORT'):
                    continue

                keep_keys.add((sym, ps))

                try:
                    raw_json = json.dumps(p, ensure_ascii=False)
                except Exception:
                    raw_json = ''

                # 这些字段可能在某一轮拉取缺失；空值时保留DB旧值
                tr_p = str(p.get('trailing_price', '') or '')
                tr_d = str(p.get('trailing_detail', '') or '')
                sl_p = str(p.get('stop_loss_price', '') or '')
                sl_d = str(p.get('stop_loss_detail', '') or '')
                tp_p = str(p.get('take_profit_price', '') or '')
                tp_d = str(p.get('take_profit_detail', '') or '')

                try:
                    tr_ck = int(p.get('trailing_checked', p.get('_trailing_checked', 0)) or 0)
                except Exception:
                    tr_ck = 0
                try:
                    sl_ck = int(p.get('stop_loss_checked', p.get('_stop_loss_checked', 0)) or 0)
                except Exception:
                    sl_ck = 0
                try:
                    tp_ck = int(p.get('take_profit_checked', p.get('_take_profit_checked', 0)) or 0)
                except Exception:
                    tp_ck = 0

                rows.append((
                    sym,
                    ps,
                    float(p.get('amount', 0) or 0),
                    float(p.get('entry_price', p.get('entryPrice', 0) or 0) or 0),
                    float(p.get('mark_price', p.get('markPrice', p.get('current_price', 0) or 0) or 0) or 0),
                    float(p.get('pnl', p.get('unRealizedProfit', 0) or 0) or 0),
                    int(float(p.get('leverage', 0) or 0) or 0),
                    float(p.get('liquidation_price', p.get('liquidationPrice', 0) or 0) or 0),
                    str(p.get('margin_type', p.get('marginType', '') or '') or ''),
                    tr_p,
                    tr_d,
                    sl_p,
                    sl_d,
                    tp_p,
                    tp_d,
                    tr_ck,
                    sl_ck,
                    tp_ck,
                    raw_json,
                    now,
                ))

            # 保护：若本轮未产生任何有效持仓行（可能是WS增量瞬时为空/启动期未就绪），
            # 不要清空current_positions，避免UI/统计瞬间归零。
            if not rows:
                try:
                    conn.close()
                except Exception:
                    pass
                return True

            # 删除不在最新快照中的持仓行（防止残留）
            try:
                if keep_keys:
                    cursor.execute('SELECT symbol, position_side FROM current_positions')
                    existing = cursor.fetchall() or []
                    to_delete = []
                    for sym, ps in existing:
                        k = (str(sym).upper(), str(ps).upper())
                        if k not in keep_keys:
                            to_delete.append(k)
                    if to_delete:
                        cursor.executemany('DELETE FROM current_positions WHERE symbol=? AND position_side=?', to_delete)
                else:
                    # keep_keys为空但rows非空的情况不应出现；为安全起见不清表
                    pass
            except Exception:
                pass

            cursor.executemany('''
                    INSERT INTO current_positions (
                        symbol, position_side, amount, entry_price, mark_price, pnl, leverage,
                        liquidation_price, margin_type,
                        trailing_price, trailing_detail,
                        stop_loss_price, stop_loss_detail,
                        take_profit_price, take_profit_detail,
                        trailing_checked, stop_loss_checked, take_profit_checked,
                        raw_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(symbol, position_side) DO UPDATE SET
                        amount=excluded.amount,
                        entry_price=excluded.entry_price,
                        mark_price=excluded.mark_price,
                        pnl=excluded.pnl,
                        leverage=CASE WHEN excluded.leverage>0 THEN excluded.leverage ELSE current_positions.leverage END,
                        liquidation_price=CASE WHEN excluded.liquidation_price>0 THEN excluded.liquidation_price ELSE current_positions.liquidation_price END,
                        margin_type=CASE WHEN excluded.margin_type<>'' THEN excluded.margin_type ELSE current_positions.margin_type END,
                        trailing_price=CASE WHEN excluded.trailing_checked=1 THEN excluded.trailing_price ELSE (CASE WHEN excluded.trailing_price<>'' THEN excluded.trailing_price ELSE current_positions.trailing_price END) END,
                        trailing_detail=CASE WHEN excluded.trailing_checked=1 THEN excluded.trailing_detail ELSE (CASE WHEN excluded.trailing_detail<>'' THEN excluded.trailing_detail ELSE current_positions.trailing_detail END) END,
                        stop_loss_price=CASE WHEN excluded.stop_loss_checked=1 THEN excluded.stop_loss_price ELSE (CASE WHEN excluded.stop_loss_price<>'' THEN excluded.stop_loss_price ELSE current_positions.stop_loss_price END) END,
                        stop_loss_detail=CASE WHEN excluded.stop_loss_checked=1 THEN excluded.stop_loss_detail ELSE (CASE WHEN excluded.stop_loss_detail<>'' THEN excluded.stop_loss_detail ELSE current_positions.stop_loss_detail END) END,
                        take_profit_price=CASE WHEN excluded.take_profit_checked=1 THEN excluded.take_profit_price ELSE (CASE WHEN excluded.take_profit_price<>'' THEN excluded.take_profit_price ELSE current_positions.take_profit_price END) END,
                        take_profit_detail=CASE WHEN excluded.take_profit_checked=1 THEN excluded.take_profit_detail ELSE (CASE WHEN excluded.take_profit_detail<>'' THEN excluded.take_profit_detail ELSE current_positions.take_profit_detail END) END,
                        trailing_checked=excluded.trailing_checked,
                        stop_loss_checked=excluded.stop_loss_checked,
                        take_profit_checked=excluded.take_profit_checked,
                        raw_json=excluded.raw_json,
                        updated_at=excluded.updated_at
                ''', rows)

            conn.commit()
            conn.close()
            return True
        except Exception as e:
            try:
                print(f"replace_current_positions失败: {e}")
            except Exception:
                pass
            return False

    def upsert_current_position_protective(self, symbol: str, position_side: str,
                                          trailing_price: str = '', trailing_detail: str = '',
                                          stop_loss_price: str = '', stop_loss_detail: str = '',
                                          take_profit_price: str = '', take_profit_detail: str = '') -> bool:
        try:
            sym = str(symbol or '').upper().strip()
            ps = str(position_side or '').upper().strip()
            if not sym or ps not in ('LONG', 'SHORT'):
                return False

            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

            cursor.execute('''
                INSERT OR IGNORE INTO current_positions (
                    symbol, position_side, amount, entry_price, mark_price, pnl, leverage,
                    liquidation_price, margin_type,
                    trailing_price, trailing_detail,
                    stop_loss_price, stop_loss_detail,
                    take_profit_price, take_profit_detail,
                    trailing_checked, stop_loss_checked, take_profit_checked,
                    raw_json, updated_at
                ) VALUES (?, ?, 0, 0, 0, 0, 0, 0, '', '', '', '', '', '', '', 0, 0, 0, '', ?)
            ''', (sym, ps, now))

            sets = []
            args = []
            if str(trailing_price or '').strip() or str(trailing_detail or '').strip():
                sets.append('trailing_price=?')
                sets.append('trailing_detail=?')
                sets.append('trailing_checked=0')
                args.extend([str(trailing_price or ''), str(trailing_detail or '')])
            if str(stop_loss_price or '').strip() or str(stop_loss_detail or '').strip():
                sets.append('stop_loss_price=?')
                sets.append('stop_loss_detail=?')
                sets.append('stop_loss_checked=0')
                args.extend([str(stop_loss_price or ''), str(stop_loss_detail or '')])
            if str(take_profit_price or '').strip() or str(take_profit_detail or '').strip():
                sets.append('take_profit_price=?')
                sets.append('take_profit_detail=?')
                sets.append('take_profit_checked=0')
                args.extend([str(take_profit_price or ''), str(take_profit_detail or '')])

            if sets:
                sets.append('updated_at=?')
                args.append(now)
                args.extend([sym, ps])
                cursor.execute(f"UPDATE current_positions SET {', '.join(sets)} WHERE symbol=? AND position_side=?", args)

            conn.commit()
            conn.close()
            return True
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            return False

    def query_current_positions(self) -> List[Dict]:
        """查询 current_positions，返回位置列表（用于UI显示）。"""
        try:
            conn = sqlite3.connect(self.db_file)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute('''
                SELECT symbol, position_side, amount, entry_price, mark_price, pnl, leverage,
                       liquidation_price, margin_type,
                       trailing_price, trailing_detail,
                       stop_loss_price, stop_loss_detail,
                       take_profit_price, take_profit_detail,
                       trailing_checked, stop_loss_checked, take_profit_checked,
                       updated_at
                FROM current_positions
                ORDER BY symbol, position_side
            ''')
            rows = cursor.fetchall() or []
            conn.close()
            out = []
            for r in rows:
                try:
                    d = dict(r)
                except Exception:
                    d = {}
                if d:
                    out.append(d)
            return out
        except Exception:
            return []

    def delete_current_position(self, symbol: str, position_side: str = None) -> bool:
        try:
            sym = str(symbol or '').upper().strip()
            ps = str(position_side or '').upper().strip() if position_side is not None else ''
            if not sym:
                return False

            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            if ps in ('LONG', 'SHORT'):
                cursor.execute('DELETE FROM current_positions WHERE symbol=? AND position_side=?', (sym, ps))
            else:
                cursor.execute('DELETE FROM current_positions WHERE symbol=?', (sym,))
            conn.commit()
            conn.close()
            return True
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            return False
    
    def save_order_log(self, log_data: Dict) -> bool:
        """保存订单日志"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            cursor.execute('''
                INSERT INTO order_logs (log_type, symbol, action, leverage, capital, quantity, price, order_id, status, message)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                log_data.get('log_type', ''),
                log_data.get('symbol', ''),
                log_data.get('action', ''),
                log_data.get('leverage', 0),
                log_data.get('capital', 0),
                log_data.get('quantity', 0),
                log_data.get('price', 0),
                log_data.get('order_id', ''),
                log_data.get('status', ''),
                log_data.get('message', '')
            ))
            
            conn.commit()
            conn.close()
            return True
            
        except Exception as e:
            print(f"保存订单日志失败: {e}")
            return False
    
    def save_system_log(self, log_level: str, component: str, message: str) -> bool:
        """保存系统日志"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            cursor.execute('''
                INSERT INTO system_logs (log_level, component, message)
                VALUES (?, ?, ?)
            ''', (log_level, component, message))
            
            conn.commit()
            conn.close()
            return True
            
        except Exception as e:
            print(f"保存系统日志失败: {e}")
            return False
    
    def save_position_history(self, position_data: Dict) -> bool:
        """保存持仓历史"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            cursor.execute('''
                INSERT INTO position_history (symbol, side, amount, entry_price, close_price, pnl, leverage, action)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ''', (
                position_data.get('symbol', ''),
                position_data.get('side', ''),
                position_data.get('amount', 0),
                position_data.get('entry_price', 0),
                position_data.get('close_price', 0),
                position_data.get('pnl', 0),
                position_data.get('leverage', 0),
                position_data.get('action', '')
            ))
            
            conn.commit()
            conn.close()
            return True
            
        except Exception as e:
            print(f"保存持仓历史失败: {e}")
            return False
    
    def query_order_logs(self, start_date: str = None, end_date: str = None, 
                        symbol: str = None, limit: int = 1000) -> List:
        """查询订单日志"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            query = "SELECT * FROM order_logs WHERE 1=1"
            params = []
            
            if start_date:
                query += " AND timestamp >= ?"
                params.append(start_date)
            
            if end_date:
                query += " AND timestamp <= ?"
                params.append(end_date)
            
            if symbol:
                query += " AND symbol LIKE ?"
                params.append(f"%{symbol}%")
            
            query += f" ORDER BY timestamp DESC LIMIT {limit}"
            
            cursor.execute(query, params)
            results = cursor.fetchall()
            
            conn.close()
            return results
            
        except Exception as e:
            print(f"查询订单日志失败: {e}")
            return []
    
    def query_system_logs(self, start_date: str = None, end_date: str = None,
                         component: str = None, limit: int = 500) -> List:
        """查询系统日志"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            query = "SELECT * FROM system_logs WHERE 1=1"
            params = []
            
            if start_date:
                query += " AND timestamp >= ?"
                params.append(start_date)
            
            if end_date:
                query += " AND timestamp <= ?"
                params.append(end_date)
            
            if component:
                query += " AND component = ?"
                params.append(component)
            
            query += f" ORDER BY timestamp DESC LIMIT {limit}"
            
            cursor.execute(query, params)
            results = cursor.fetchall()
            
            conn.close()
            return results
            
        except Exception as e:
            print(f"查询系统日志失败: {e}")
            return []
    
    def query_position_history(self, symbol: str = None, limit: int = 100) -> List:
        """查询持仓历史"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            query = "SELECT * FROM position_history WHERE 1=1"
            params = []
            
            if symbol:
                query += " AND symbol = ?"
                params.append(symbol)
            
            query += f" ORDER BY timestamp DESC LIMIT {limit}"
            
            cursor.execute(query, params)
            results = cursor.fetchall()
            
            conn.close()
            return results
            
        except Exception as e:
            print(f"查询持仓历史失败: {e}")
            return []
    
    def save_strategy_config(self, config_name: str, config_data: str) -> bool:
        """保存策略配置"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            cursor.execute('''
                INSERT OR REPLACE INTO strategy_config (config_name, config_data, updated_at)
                VALUES (?, ?, ?)
            ''', (config_name, config_data, datetime.now().isoformat()))
            
            conn.commit()
            conn.close()
            return True
            
        except Exception as e:
            print(f"保存策略配置失败: {e}")
            return False
    
    def load_strategy_config(self, config_name: str) -> Optional[str]:
        """加载策略配置"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            cursor.execute(
                "SELECT config_data FROM strategy_config WHERE config_name = ?",
                (config_name,)
            )
            result = cursor.fetchone()
            
            conn.close()
            return result[0] if result else None
            
        except Exception as e:
            print(f"加载策略配置失败: {e}")
            return None
    
    def clear_old_logs(self, days: int = 30) -> bool:
        """清理旧日志"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            cursor.execute(f'''
                DELETE FROM order_logs 
                WHERE timestamp < datetime('now', '-{days} days')
            ''')
            
            cursor.execute(f'''
                DELETE FROM system_logs 
                WHERE timestamp < datetime('now', '-{days} days')
            ''')
            
            conn.commit()
            conn.close()
            return True
            
        except Exception as e:
            print(f"清理旧日志失败: {e}")
            return False
    
    def update_trade_cycle_second_leg_close(self, *, symbol: str, api_fingerprint: str, cycle_id: int,
                                           close_ts: str = None, close_side: str = '', close_price: float = None,
                                           order_id: str = '', realized_pnl: float = None) -> bool:
        """记录第二腿平仓信息"""
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            cid = int(cycle_id or 0)
            if not sym or not fp or cid <= 0:
                return False
            
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            sets = []
            args = []
            
            if close_ts:
                sets.append('second_leg_close_ts=?')
                args.append(str(close_ts))
            if close_side:
                sets.append('second_leg_close_side=?')
                args.append(str(close_side).upper().strip())
            if close_price is not None:
                sets.append('second_leg_close_price=?')
                args.append(float(close_price))
            if order_id:
                sets.append('second_leg_close_order_id=?')
                args.append(str(order_id))
            if realized_pnl is not None:
                sets.append('second_leg_realized_pnl=?')
                args.append(float(realized_pnl))
            
            if not sets:
                conn.close()
                return False
            
            sets.append('updated_at=?')
            args.append(self._now_iso())
            args.extend([sym, fp, cid])
            
            cursor.execute(
                f"UPDATE trade_cycles SET {', '.join(sets)} WHERE symbol=? AND api_fingerprint=? AND cycle_id=?",
                args
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            try:
                print(f"update_trade_cycle_second_leg_close失败: {e}")
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
            return False
    
    def update_trade_cycle_protective_plans(self, *, symbol: str, api_fingerprint: str, cycle_id: int,
                                           trailing_price: float = None, stop_loss_price: float = None) -> bool:
        """记录计划的跟踪/止损价格"""
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            cid = int(cycle_id or 0)
            if not sym or not fp or cid <= 0:
                return False
            
            sets = []
            args = []
            
            if trailing_price is not None and trailing_price > 0:
                sets.append('planned_trailing_price=?')
                args.append(float(trailing_price))
            if stop_loss_price is not None and stop_loss_price > 0:
                sets.append('planned_stop_loss_price=?')
                args.append(float(stop_loss_price))
            
            if not sets:
                return False
            
            sets.append('updated_at=?')
            args.append(self._now_iso())
            args.extend([sym, fp, cid])
            
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute(
                f"UPDATE trade_cycles SET {', '.join(sets)} WHERE symbol=? AND api_fingerprint=? AND cycle_id=?",
                args
            )
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            try:
                print(f"update_trade_cycle_protective_plans失败: {e}")
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
            return False
    
    def mark_trade_cycle_auto_close(self, *, symbol: str, api_fingerprint: str, cycle_id: int,
                                   close_reason: str = '') -> bool:
        """标记为自动平仓"""
        try:
            sym = str(symbol or '').upper().strip()
            fp = str(api_fingerprint or '').strip()
            cid = int(cycle_id or 0)
            if not sym or not fp or cid <= 0:
                return False
            
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE trade_cycles
                SET is_auto_close=1, close_reason=?, updated_at=?
                WHERE symbol=? AND api_fingerprint=? AND cycle_id=?
            ''', (
                str(close_reason or '系统自动平仓'),
                self._now_iso(),
                sym,
                fp,
                cid,
            ))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            try:
                print(f"mark_trade_cycle_auto_close失败: {e}")
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
            return False
    
    def record_order_success(self, *, symbol: str, position_side: str, order_type: str,
                            price: float, qty: float, order_id: str, is_auto: bool = False,
                            api_fingerprint: str = '', cycle_id: int = None) -> bool:
        """统一记录下单成功"""
        try:
            sym = str(symbol or '').upper().strip()
            ps = str(position_side or '').upper().strip()
            if not sym or ps not in ('LONG', 'SHORT'):
                return False
            
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            
            # 1. 记录到 order_logs
            try:
                cursor.execute('''
                    INSERT INTO order_logs (log_type, symbol, action, price, quantity, order_id, status, message)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    '自动下单' if is_auto else '手工下单',
                    sym,
                    f"{ps}_{order_type}",
                    float(price or 0),
                    float(qty or 0),
                    str(order_id or ''),
                    'SUCCESS',
                    f"{'自动' if is_auto else '手工'}下单成功"
                ))
            except Exception:
                pass
            
            # 2. 记录到 trade_events
            if api_fingerprint and cycle_id:
                try:
                    cursor.execute('''
                        INSERT INTO trade_events (
                            symbol, api_fingerprint, cycle_id, event_type, position_side,
                            qty, price, order_id, is_auto, message
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', (
                        sym,
                        str(api_fingerprint),
                        int(cycle_id),
                        order_type,
                        ps,
                        float(qty or 0),
                        float(price or 0),
                        str(order_id or ''),
                        1 if is_auto else 0,
                        f"{'自动' if is_auto else '手工'}下单: {order_type}"
                    ))
                except Exception:
                    pass
            
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            try:
                print(f"record_order_success失败: {e}")
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
            return False
    
    # ========== 自动下单固定币种清单管理 ==========
    
    def get_auto_order_symbols(self) -> List[str]:
        """获取自动下单的固定币种清单（仅返回启用的）"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('SELECT symbol FROM auto_order_symbols WHERE enabled=1 ORDER BY symbol')
            rows = cursor.fetchall()
            conn.close()
            return [row[0] for row in rows if row[0]]
        except Exception as e:
            print(f"获取自动下单币种清单失败: {e}")
            return []
    
    def add_auto_order_symbol(self, symbol: str, note: str = '') -> bool:
        """添加币种到自动下单清单"""
        try:
            sym = str(symbol or '').upper().strip()
            if not sym:
                return False
            
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                INSERT OR REPLACE INTO auto_order_symbols (symbol, enabled, updated_at, note)
                VALUES (?, 1, ?, ?)
            ''', (sym, self._now_iso(), note))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"添加自动下单币种失败: {e}")
            return False
    
    def remove_auto_order_symbol(self, symbol: str) -> bool:
        """从自动下单清单中删除币种"""
        try:
            sym = str(symbol or '').upper().strip()
            if not sym:
                return False
            
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('DELETE FROM auto_order_symbols WHERE symbol=?', (sym,))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"删除自动下单币种失败: {e}")
            return False
    
    def toggle_auto_order_symbol(self, symbol: str, enabled: bool) -> bool:
        """启用/禁用自动下单币种"""
        try:
            sym = str(symbol or '').upper().strip()
            if not sym:
                return False
            
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                UPDATE auto_order_symbols SET enabled=?, updated_at=? WHERE symbol=?
            ''', (1 if enabled else 0, self._now_iso(), sym))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"切换自动下单币种状态失败: {e}")
            return False
    
    def get_all_auto_order_symbols_with_status(self) -> List[Dict]:
        """获取所有自动下单币种（包括禁用的），用于UI显示"""
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                SELECT symbol, enabled, added_at, updated_at, note 
                FROM auto_order_symbols 
                ORDER BY symbol
            ''')
            rows = cursor.fetchall()
            conn.close()
            
            result = []
            for row in rows:
                result.append({
                    'symbol': row[0],
                    'enabled': bool(row[1]),
                    'added_at': row[2],
                    'updated_at': row[3],
                    'note': row[4] or ''
                })
            return result
        except Exception as e:
            print(f"获取自动下单币种清单（含状态）失败: {e}")
            return []

    def get_oneu_rebalance_symbols(self) -> List[str]:
        try:
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('SELECT symbol FROM oneu_rebalance_symbols WHERE enabled=1 ORDER BY symbol')
            rows = cursor.fetchall()
            conn.close()
            return [row[0] for row in rows if row and row[0]]
        except Exception as e:
            print(f"获取oneu_rebalance_symbols失败: {e}")
            return []

    def add_oneu_rebalance_symbol(self, symbol: str) -> bool:
        try:
            sym = str(symbol or '').upper().strip()
            if not sym:
                return False
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('''
                INSERT OR REPLACE INTO oneu_rebalance_symbols (symbol, enabled, updated_at)
                VALUES (?, 1, ?)
            ''', (sym, self._now_iso()))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"添加oneu_rebalance_symbol失败: {e}")
            return False

    def remove_oneu_rebalance_symbol(self, symbol: str) -> bool:
        try:
            sym = str(symbol or '').upper().strip()
            if not sym:
                return False
            conn = sqlite3.connect(self.db_file)
            cursor = conn.cursor()
            cursor.execute('DELETE FROM oneu_rebalance_symbols WHERE symbol=?', (sym,))
            conn.commit()
            conn.close()
            return True
        except Exception as e:
            print(f"删除oneu_rebalance_symbol失败: {e}")
            return False
