# -*- coding: utf-8 -*-

import os
import sqlite3
import time
import uuid
import shutil
import zipfile
import json
import hashlib
import difflib
from datetime import datetime


class IssueStore:
    def __init__(self, root_dir: str):
        self.root_dir = os.path.abspath(root_dir or '').strip() if root_dir else ''
        if not self.root_dir:
            self.root_dir = os.path.join(os.path.expanduser('~'), 'XiamiBackups')
        os.makedirs(self.root_dir, exist_ok=True)

        self.store_dir = os.path.join(self.root_dir, 'issue_tracker')
        os.makedirs(self.store_dir, exist_ok=True)

        self.snapshots_dir = os.path.join(self.store_dir, 'snapshots')
        os.makedirs(self.snapshots_dir, exist_ok=True)

        self.db_path = os.path.join(self.store_dir, 'issues.db')
        self._init_db()

        self.session_id = self._gen_session_id()

    def _gen_session_id(self) -> str:
        try:
            ts = datetime.now().strftime('%Y%m%d-%H%M%S')
        except Exception:
            ts = str(int(time.time()))
        try:
            r = uuid.uuid4().hex[:8]
        except Exception:
            r = '00000000'
        return f'{ts}-{r}'

    def _connect(self):
        return sqlite3.connect(self.db_path)

    def _init_db(self):
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS issue_threads (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id TEXT UNIQUE,
                    title TEXT,
                    description TEXT,
                    status TEXT,
                    tags TEXT,
                    created_at TEXT,
                    updated_at TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS issue_entries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id TEXT,
                    entry_type TEXT,
                    content TEXT,
                    created_at TEXT
                )
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS issue_links (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    thread_id TEXT,
                    file_path TEXT,
                    line_start INTEGER,
                    line_end INTEGER,
                    note TEXT,
                    created_at TEXT
                )
                """
            )

            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS issue_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    snapshot_id TEXT UNIQUE,
                    thread_id TEXT,
                    keywords TEXT,
                    summary TEXT,
                    files_json TEXT,
                    zip_path TEXT,
                    diff_path TEXT,
                    created_at TEXT
                )
                """
            )
            conn.commit()
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _sha256_file(self, p: str) -> str:
        try:
            h = hashlib.sha256()
            with open(p, 'rb') as f:
                while True:
                    b = f.read(1024 * 1024)
                    if not b:
                        break
                    h.update(b)
            return h.hexdigest()
        except Exception:
            return ''

    def _read_text(self, p: str) -> str:
        try:
            with open(p, 'r', encoding='utf-8', errors='ignore') as f:
                return f.read()
        except Exception:
            try:
                with open(p, 'r', errors='ignore') as f:
                    return f.read()
            except Exception:
                return ''

    def _write_text(self, p: str, s: str):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8', errors='ignore') as f:
            f.write(s)

    def _list_snapshot_rows(self, *, thread_id: str = '', query: str = '', limit: int = 200):
        q = str(query or '').strip().lower()
        tid = str(thread_id or '').strip()
        conn = self._connect()
        try:
            cur = conn.cursor()
            if tid and q:
                like = f'%{q}%'
                cur.execute(
                    """
                    SELECT snapshot_id, thread_id, keywords, summary, files_json, zip_path, diff_path, created_at
                    FROM issue_snapshots
                    WHERE thread_id=? AND (lower(keywords) LIKE ? OR lower(summary) LIKE ? OR lower(snapshot_id) LIKE ?)
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (tid, like, like, like, int(limit or 200)),
                )
            elif tid:
                cur.execute(
                    """
                    SELECT snapshot_id, thread_id, keywords, summary, files_json, zip_path, diff_path, created_at
                    FROM issue_snapshots
                    WHERE thread_id=?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (tid, int(limit or 200)),
                )
            elif q:
                like = f'%{q}%'
                cur.execute(
                    """
                    SELECT snapshot_id, thread_id, keywords, summary, files_json, zip_path, diff_path, created_at
                    FROM issue_snapshots
                    WHERE lower(thread_id) LIKE ? OR lower(keywords) LIKE ? OR lower(summary) LIKE ? OR lower(snapshot_id) LIKE ?
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (like, like, like, like, int(limit or 200)),
                )
            else:
                cur.execute(
                    """
                    SELECT snapshot_id, thread_id, keywords, summary, files_json, zip_path, diff_path, created_at
                    FROM issue_snapshots
                    ORDER BY id DESC
                    LIMIT ?
                    """,
                    (int(limit or 200),),
                )
            return cur.fetchall() or []
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def list_snapshots(self, *, thread_id: str = '', query: str = '', limit: int = 200):
        rows = self._list_snapshot_rows(thread_id=thread_id, query=query, limit=limit)
        out = []
        for r in rows:
            out.append(
                {
                    'snapshot_id': r[0],
                    'thread_id': r[1],
                    'keywords': r[2],
                    'summary': r[3],
                    'files_json': r[4],
                    'zip_path': r[5],
                    'diff_path': r[6],
                    'created_at': r[7],
                }
            )
        return out

    def create_snapshot(
        self,
        *,
        thread_id: str,
        project_root: str,
        keywords: str = '',
        summary: str = '',
        include_project_root_rel: bool = True,
    ) -> str:
        tid = str(thread_id or '').strip()
        if not tid:
            return ''

        root = os.path.abspath(project_root or '')
        now = self._now()
        try:
            ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        except Exception:
            ts = str(int(time.time()))
        snap_id = f'{ts}_{uuid.uuid4().hex[:8]}'
        snap_dir = os.path.join(self.snapshots_dir, snap_id)
        os.makedirs(snap_dir, exist_ok=True)

        # 默认以“关联文件”为备份范围（你在问题里关联过哪些文件，就备份哪些）
        links = self.list_links(tid) or []
        file_paths = []
        for lk in links:
            p = str(lk.get('file_path') or '').strip()
            if not p:
                continue
            if p not in file_paths:
                file_paths.append(p)

        files_meta = []
        for p in file_paths:
            ap = os.path.abspath(p)
            if not os.path.exists(ap) or not os.path.isfile(ap):
                continue
            rel = ''
            if include_project_root_rel and root and os.path.isdir(root):
                try:
                    rel = os.path.relpath(ap, root)
                except Exception:
                    rel = ''
            if not rel or rel.startswith('..'):
                rel = os.path.basename(ap)

            dst = os.path.join(snap_dir, 'files', rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                shutil.copy2(ap, dst)
            except Exception:
                continue

            files_meta.append(
                {
                    'path': ap,
                    'rel': rel,
                    'sha256': self._sha256_file(ap),
                }
            )

        # diff：与同 thread 的上一个 snapshot 对比（如果存在）
        diff_path = ''
        try:
            prev = self._list_snapshot_rows(thread_id=tid, query='', limit=1)
        except Exception:
            prev = []
        if prev:
            prev_zip = str(prev[0][5] or '').strip()
            if prev_zip and os.path.exists(prev_zip):
                try:
                    diff_lines = []
                    with zipfile.ZipFile(prev_zip, 'r') as zprev:
                        for fm in files_meta:
                            rel = fm.get('rel') or ''
                            prev_member = os.path.join('files', rel).replace('\\', '/')
                            prev_text = ''
                            try:
                                prev_text = zprev.read(prev_member).decode('utf-8', errors='ignore')
                            except Exception:
                                prev_text = ''
                            cur_text = self._read_text(fm.get('path') or '')
                            if prev_text == cur_text:
                                continue
                            diff_lines.extend(
                                difflib.unified_diff(
                                    prev_text.splitlines(True),
                                    cur_text.splitlines(True),
                                    fromfile=f"prev/{rel}",
                                    tofile=f"cur/{rel}",
                                )
                            )
                    if diff_lines:
                        diff_path = os.path.join(snap_dir, 'diff.patch')
                        self._write_text(diff_path, ''.join(diff_lines))
                except Exception:
                    diff_path = ''

        manifest = {
            'snapshot_id': snap_id,
            'thread_id': tid,
            'created_at': now,
            'keywords': str(keywords or '').strip(),
            'summary': str(summary or '').strip(),
            'project_root': root,
            'files': files_meta,
        }
        man_path = os.path.join(snap_dir, 'manifest.json')
        try:
            with open(man_path, 'w', encoding='utf-8') as f:
                json.dump(manifest, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

        zip_path = os.path.join(self.snapshots_dir, f'snapshot_{snap_id}.zip')
        try:
            with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as z:
                if os.path.exists(man_path):
                    z.write(man_path, arcname='manifest.json')
                if diff_path and os.path.exists(diff_path):
                    z.write(diff_path, arcname='diff.patch')
                files_root = os.path.join(snap_dir, 'files')
                if os.path.isdir(files_root):
                    for base, _dirs, files in os.walk(files_root):
                        for fn in files:
                            p = os.path.join(base, fn)
                            try:
                                arc = os.path.join('files', os.path.relpath(p, files_root))
                            except Exception:
                                arc = os.path.join('files', fn)
                            try:
                                z.write(p, arcname=arc)
                            except Exception:
                                continue
        except Exception:
            return ''

        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO issue_snapshots(snapshot_id,thread_id,keywords,summary,files_json,zip_path,diff_path,created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    snap_id,
                    tid,
                    str(keywords or ''),
                    str(summary or ''),
                    json.dumps(files_meta, ensure_ascii=False),
                    zip_path,
                    diff_path,
                    now,
                ),
            )
            conn.commit()
        finally:
            try:
                conn.close()
            except Exception:
                pass
        self._backup_db()
        return snap_id

    def restore_snapshot(self, *, snapshot_id: str) -> bool:
        sid = str(snapshot_id or '').strip()
        if not sid:
            return False
        rows = self._list_snapshot_rows(thread_id='', query=sid, limit=20)
        row = None
        for r in rows:
            if str(r[0] or '').strip() == sid:
                row = r
                break
        if not row:
            return False
        zip_path = str(row[5] or '').strip()
        if not zip_path or not os.path.exists(zip_path):
            return False

        # 还原前：把“当前版本（将被覆盖的文件）”做一次临时备份，防误操作
        try:
            ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        except Exception:
            ts = str(int(time.time()))
        safety_zip = os.path.join(self.snapshots_dir, f'pre_restore_{sid}_{ts}.zip')

        try:
            with zipfile.ZipFile(zip_path, 'r') as z:
                try:
                    files_json = z.read('manifest.json').decode('utf-8', errors='ignore')
                    man = json.loads(files_json)
                except Exception:
                    man = {}
                files = man.get('files') or []
                with zipfile.ZipFile(safety_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zsafe:
                    for fm in files:
                        ap = str(fm.get('path') or '').strip()
                        rel = str(fm.get('rel') or '').strip() or os.path.basename(ap)
                        if ap and os.path.exists(ap) and os.path.isfile(ap):
                            try:
                                zsafe.write(ap, arcname=os.path.join('files', rel))
                            except Exception:
                                pass

                for fm in files:
                    ap = str(fm.get('path') or '').strip()
                    rel = str(fm.get('rel') or '').strip() or os.path.basename(ap)
                    if not ap:
                        continue
                    member = os.path.join('files', rel).replace('\\', '/')
                    try:
                        data = z.read(member)
                    except Exception:
                        continue
                    try:
                        os.makedirs(os.path.dirname(ap), exist_ok=True)
                    except Exception:
                        pass
                    try:
                        with open(ap, 'wb') as f:
                            f.write(data)
                    except Exception:
                        continue
        except Exception:
            return False
        return True

    def _now(self) -> str:
        try:
            return datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        except Exception:
            return str(int(time.time()))

    def _backup_db(self):
        try:
            ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        except Exception:
            ts = str(int(time.time()))
        dst = os.path.join(self.store_dir, f'issues_{ts}.db.bak')
        try:
            shutil.copy2(self.db_path, dst)
        except Exception:
            return ''
        return dst

    def create_thread(self, *, title: str, description: str = '', status: str = 'open', tags: str = '') -> str:
        thread_id = uuid.uuid4().hex[:12]
        now = self._now()
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO issue_threads(thread_id,title,description,status,tags,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                (thread_id, str(title or '').strip(), str(description or ''), str(status or 'open'), str(tags or ''), now, now),
            )
            conn.commit()
        finally:
            try:
                conn.close()
            except Exception:
                pass
        self._backup_db()
        return thread_id

    def add_entry(self, *, thread_id: str, content: str, entry_type: str = 'progress') -> bool:
        now = self._now()
        conn = self._connect()
        ok = False
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO issue_entries(thread_id,entry_type,content,created_at) VALUES (?,?,?,?)",
                (str(thread_id or '').strip(), str(entry_type or 'progress'), str(content or ''), now),
            )
            cur.execute("UPDATE issue_threads SET updated_at=? WHERE thread_id=?", (now, str(thread_id or '').strip()))
            conn.commit()
            ok = True
        finally:
            try:
                conn.close()
            except Exception:
                pass
        if ok:
            self._backup_db()
        return ok

    def add_link(self, *, thread_id: str, file_path: str, line_start: int = 0, line_end: int = 0, note: str = '') -> bool:
        now = self._now()
        conn = self._connect()
        ok = False
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO issue_links(thread_id,file_path,line_start,line_end,note,created_at) VALUES (?,?,?,?,?,?)",
                (str(thread_id or '').strip(), str(file_path or ''), int(line_start or 0), int(line_end or 0), str(note or ''), now),
            )
            cur.execute("UPDATE issue_threads SET updated_at=? WHERE thread_id=?", (now, str(thread_id or '').strip()))
            conn.commit()
            ok = True
        finally:
            try:
                conn.close()
            except Exception:
                pass
        if ok:
            self._backup_db()
        return ok

    def update_status(self, *, thread_id: str, status: str) -> bool:
        now = self._now()
        conn = self._connect()
        ok = False
        try:
            cur = conn.cursor()
            cur.execute(
                "UPDATE issue_threads SET status=?, updated_at=? WHERE thread_id=?",
                (str(status or ''), now, str(thread_id or '').strip()),
            )
            conn.commit()
            ok = True
        finally:
            try:
                conn.close()
            except Exception:
                pass
        if ok:
            self._backup_db()
        return ok

    def get_thread(self, thread_id: str):
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT thread_id,title,description,status,tags,created_at,updated_at FROM issue_threads WHERE thread_id=?",
                (str(thread_id or '').strip(),),
            )
            r = cur.fetchone()
            if not r:
                return None
            return {
                'thread_id': r[0],
                'title': r[1],
                'description': r[2],
                'status': r[3],
                'tags': r[4],
                'created_at': r[5],
                'updated_at': r[6],
            }
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def list_threads(self, *, query: str = '', limit: int = 500):
        q = str(query or '').strip().lower()
        conn = self._connect()
        try:
            cur = conn.cursor()
            if q:
                like = f'%{q}%'
                cur.execute(
                    """
                    SELECT thread_id,title,description,status,tags,created_at,updated_at
                    FROM issue_threads
                    WHERE lower(thread_id) LIKE ? OR lower(title) LIKE ? OR lower(description) LIKE ? OR lower(tags) LIKE ?
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (like, like, like, like, int(limit or 500)),
                )
            else:
                cur.execute(
                    """
                    SELECT thread_id,title,description,status,tags,created_at,updated_at
                    FROM issue_threads
                    ORDER BY updated_at DESC
                    LIMIT ?
                    """,
                    (int(limit or 500),),
                )
            rows = cur.fetchall() or []
            out = []
            for r in rows:
                out.append(
                    {
                        'thread_id': r[0],
                        'title': r[1],
                        'description': r[2],
                        'status': r[3],
                        'tags': r[4],
                        'created_at': r[5],
                        'updated_at': r[6],
                    }
                )
            return out
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def list_entries(self, thread_id: str, limit: int = 5000):
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT entry_type, content, created_at FROM issue_entries WHERE thread_id=? ORDER BY id ASC LIMIT ?",
                (str(thread_id or '').strip(), int(limit or 5000)),
            )
            rows = cur.fetchall() or []
            return [{'type': r[0], 'content': r[1], 'created_at': r[2]} for r in rows]
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def list_links(self, thread_id: str, limit: int = 2000):
        conn = self._connect()
        try:
            cur = conn.cursor()
            cur.execute(
                "SELECT file_path,line_start,line_end,note,created_at FROM issue_links WHERE thread_id=? ORDER BY id ASC LIMIT ?",
                (str(thread_id or '').strip(), int(limit or 2000)),
            )
            rows = cur.fetchall() or []
            return [
                {
                    'file_path': r[0],
                    'line_start': r[1],
                    'line_end': r[2],
                    'note': r[3],
                    'created_at': r[4],
                }
                for r in rows
            ]
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def export_zip(self, *, out_dir: str, include_source: bool, project_root: str):
        os.makedirs(out_dir, exist_ok=True)
        try:
            ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        except Exception:
            ts = str(int(time.time()))
        zip_path = os.path.join(out_dir, f'issue_export_{ts}.zip')

        md_path = os.path.join(out_dir, f'issue_export_{ts}.md')
        try:
            with open(md_path, 'w', encoding='utf-8') as f:
                f.write(self.render_markdown())
        except Exception:
            md_path = ''

        db_copy = os.path.join(out_dir, f'issues_{ts}.db')
        try:
            shutil.copy2(self.db_path, db_copy)
        except Exception:
            db_copy = ''

        with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            if db_copy and os.path.exists(db_copy):
                z.write(db_copy, arcname='issues.db')
            if md_path and os.path.exists(md_path):
                z.write(md_path, arcname='issues.md')
            if include_source:
                self._zip_source(z, project_root)

        try:
            if db_copy and os.path.exists(db_copy):
                os.remove(db_copy)
        except Exception:
            pass
        try:
            if md_path and os.path.exists(md_path):
                os.remove(md_path)
        except Exception:
            pass

        return zip_path

    def _zip_source(self, z: zipfile.ZipFile, project_root: str):
        root = os.path.abspath(project_root or '')
        if not root or not os.path.isdir(root):
            return

        skip_dirs = {
            'logs',
            '__pycache__',
            '.git',
            'PyQt5',
        }
        skip_files = {
            'trading_logs.db',
        }

        for base, dirs, files in os.walk(root):
            try:
                rel_base = os.path.relpath(base, root)
            except Exception:
                rel_base = ''

            parts = [p for p in rel_base.split(os.sep) if p and p != '.']
            if parts and parts[0] in skip_dirs:
                dirs[:] = []
                continue
            if any(p in skip_dirs for p in parts):
                dirs[:] = []
                continue

            dirs[:] = [d for d in dirs if d not in skip_dirs]

            for fn in files:
                if fn in skip_files:
                    continue
                low = fn.lower()
                if low.endswith(('.py', '.ini', '.bat', '.txt', '.html', '.js', '.css', '.json', '.md')):
                    p = os.path.join(base, fn)
                    try:
                        arc = os.path.join('source', os.path.relpath(p, root))
                    except Exception:
                        arc = os.path.join('source', fn)
                    try:
                        z.write(p, arcname=arc)
                    except Exception:
                        continue

    def render_markdown(self) -> str:
        ths = self.list_threads(query='', limit=2000) or []
        lines = []
        lines.append('# Issue Tracker Export')
        lines.append('')
        lines.append(f'- SessionId: {self.session_id}')
        lines.append(f'- ExportedAt: {self._now()}')
        lines.append(f'- TotalThreads: {len(ths)}')
        lines.append('')

        for t in ths:
            tid = t.get('thread_id')
            lines.append(f"## {t.get('title') or ''}  ({tid})")
            lines.append('')
            lines.append(f"- Status: {t.get('status')}")
            lines.append(f"- Tags: {t.get('tags')}")
            lines.append(f"- CreatedAt: {t.get('created_at')}")
            lines.append(f"- UpdatedAt: {t.get('updated_at')}")
            lines.append('')
            desc = str(t.get('description') or '').strip()
            if desc:
                lines.append(desc)
                lines.append('')

            links = self.list_links(tid) or []
            if links:
                lines.append('### Links')
                lines.append('')
                for lk in links:
                    fp = lk.get('file_path') or ''
                    ls = lk.get('line_start') or 0
                    le = lk.get('line_end') or 0
                    note = lk.get('note') or ''
                    lines.append(f'- {fp}:{ls}-{le} {note}'.strip())
                lines.append('')

            ents = self.list_entries(tid) or []
            if ents:
                lines.append('### Entries')
                lines.append('')
                for e in ents:
                    lines.append(f"- [{e.get('created_at')}] ({e.get('type')}) {e.get('content')}")
                lines.append('')

        return '\n'.join(lines)
