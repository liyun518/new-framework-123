import datetime as _dt
import json
import os
import sys
from collections import Counter, defaultdict
from getpass import getpass
from typing import Any, Dict, Iterable, List, Optional, Tuple

import requests


def _env(name: str, default: Optional[str] = None) -> Optional[str]:
  v = os.environ.get(name)
  if v is None:
    return default
  v = str(v)
  return v if v != "" else default


def _prompt(text: str, default: Optional[str] = None) -> str:
  if default is not None and default != "":
    msg = f"{text} (默认: {default}): "
  else:
    msg = f"{text}: "
  v = input(msg).strip()
  if not v and default is not None:
    return str(default)
  return v


def _normalize_token(token: str) -> str:
  t = str(token or "").strip()
  if not t:
    return ""

  # Remove surrounding quotes
  if (t.startswith('"') and t.endswith('"')) or (t.startswith("'") and t.endswith("'")):
    t = t[1:-1].strip()

  # Remove Bearer prefix
  if t.lower().startswith("bearer "):
    t = t.split(None, 1)[1].strip() if len(t.split(None, 1)) == 2 else ""

  # If user pasted with spaces, keep last segment
  if " " in t:
    parts = [p for p in t.split(" ") if p]
    t = parts[-1].strip() if parts else ""

  return t


def _looks_like_jwt(token: str) -> bool:
  t = str(token or "")
  if not t:
    return False
  if " " in t or "\t" in t or "\n" in t:
    return False
  # JWT has 3 segments separated by '.'
  return t.count(".") == 2


def _safe_json(resp: requests.Response) -> Any:
  try:
    return resp.json()
  except Exception:
    return {"error": "invalid_json", "status": resp.status_code, "text": (resp.text or "")[:500]}


def _login(
  session: requests.Session,
  nofx_base_url: str,
  email: str,
  password: str,
  otp_code: Optional[str],
) -> Tuple[str, str]:
  base = nofx_base_url.rstrip("/")
  r = session.post(f"{base}/api/login", json={"email": email, "password": password}, timeout=20)
  data = _safe_json(r)
  if r.status_code != 200:
    raise RuntimeError(f"login failed: http={r.status_code} body={data}")

  if isinstance(data, dict) and data.get("requires_otp"):
    user_id = str(data.get("user_id") or "").strip()
    if not user_id:
      raise RuntimeError("login requires OTP but user_id missing")
    if not otp_code:
      raise RuntimeError("login requires OTP: set NOFX_OTP_CODE env var")

    vr = session.post(
      f"{base}/api/verify-otp",
      json={"user_id": user_id, "otp_code": otp_code},
      timeout=20,
    )
    vdata = _safe_json(vr)
    if vr.status_code != 200:
      raise RuntimeError(f"verify-otp failed: http={vr.status_code} body={vdata}")

    token = str(vdata.get("token") or "").strip()
    email2 = str(vdata.get("email") or email)
    if not token:
      # Some deployments may authenticate via cookie/session and not return token
      return "", email2
    return token, email2

  token = str((data or {}).get("token") or "").strip() if isinstance(data, dict) else ""
  email2 = str((data or {}).get("email") or email) if isinstance(data, dict) else email
  if not token:
    # Some deployments authenticate via cookie/session and do not return a JWT.
    # In that case we proceed without Authorization header and rely on session cookies.
    return "", email2
  return token, email2


def _get(session: requests.Session, nofx_base_url: str, path: str, token: str) -> Any:
  base = nofx_base_url.rstrip("/")
  headers: Dict[str, str] = {}
  if token:
    headers["Authorization"] = f"Bearer {token}"
  r = session.get(f"{base}{path}", headers=headers, timeout=30)
  data = _safe_json(r)
  if r.status_code != 200:
    raise RuntimeError(f"GET {path} failed: http={r.status_code} body={data}")
  return data


def _get_my_traders(session: requests.Session, nofx_base_url: str, token: str) -> List[Dict[str, Any]]:
  data = _get(session, nofx_base_url, "/api/my-traders", token)
  if isinstance(data, list):
    return [x for x in data if isinstance(x, dict)]
  if isinstance(data, dict) and isinstance(data.get("traders"), list):
    return [x for x in data.get("traders") if isinstance(x, dict)]
  return []


def _fetch_decisions_all(
  session: requests.Session,
  nofx_base_url: str,
  token: str,
  trader_id: str,
) -> List[Dict[str, Any]]:
  # Frontend uses /api/decisions?trader_id=...
  # Some builds may support pagination; we try limit/offset first, then fallback.
  base_path = f"/api/decisions?trader_id={trader_id}"

  # Try pagination (best-effort)
  all_items: List[Dict[str, Any]] = []
  limit = 200
  offset = 0
  tried_pagination = False

  for _ in range(200):
    path = f"{base_path}&limit={limit}&offset={offset}"
    try:
      tried_pagination = True
      chunk = _get(session, nofx_base_url, path, token)
      if not isinstance(chunk, list):
        raise RuntimeError("pagination response not list")
      items = [x for x in chunk if isinstance(x, dict)]
      all_items.extend(items)
      if len(items) < limit:
        return all_items
      offset += limit
    except Exception:
      break

  if tried_pagination and all_items:
    return all_items

  data = _get(session, nofx_base_url, base_path, token)
  if isinstance(data, list):
    return [x for x in data if isinstance(x, dict)]
  if isinstance(data, dict) and isinstance(data.get("records"), list):
    return [x for x in data.get("records") if isinstance(x, dict)]
  return []


def _iter_actions(records: Iterable[Dict[str, Any]]) -> Iterable[Dict[str, Any]]:
  for r in records:
    decs = r.get("decisions")
    if isinstance(decs, list):
      for a in decs:
        if isinstance(a, dict):
          yield a


def _summarize(records: List[Dict[str, Any]]) -> Dict[str, Any]:
  actions = list(_iter_actions(records))

  action_counts = Counter(str(a.get("action") or "").strip() for a in actions)
  symbol_counts = Counter(str(a.get("symbol") or "").strip() for a in actions)
  success_vals = [bool(a.get("success")) for a in actions if "success" in a]
  success_rate = (sum(1 for x in success_vals if x) / len(success_vals)) if success_vals else None

  # Reasons: collect short list (avoid huge file)
  reasons: List[str] = []
  for a in actions:
    rs = a.get("reasoning")
    if isinstance(rs, str) and rs.strip():
      reasons.append(rs.strip())
  reasons = reasons[:200]

  return {
    "record_count": len(records),
    "action_count": len(actions),
    "success_rate": success_rate,
    "actions_top": action_counts.most_common(50),
    "symbols_top": symbol_counts.most_common(50),
    "reasoning_samples": reasons,
  }


def _write_jsonl(path: str, items: List[Dict[str, Any]]) -> None:
  with open(path, "w", encoding="utf-8") as f:
    for it in items:
      f.write(json.dumps(it, ensure_ascii=False))
      f.write("\n")


def _write_md(path: str, title: str, summary_by_trader: Dict[str, Dict[str, Any]]) -> None:
  lines: List[str] = []
  lines.append(f"# {title}\n")
  for trader_id, s in summary_by_trader.items():
    lines.append(f"## trader_id = `{trader_id}`\n")
    lines.append(f"- record_count: `{s.get('record_count')}`")
    lines.append(f"- action_count: `{s.get('action_count')}`")
    sr = s.get("success_rate")
    if sr is None:
      lines.append(f"- success_rate: `N/A`")
    else:
      lines.append(f"- success_rate: `{sr:.4f}`")

    lines.append("\n### actions_top\n")
    for k, v in s.get("actions_top") or []:
      lines.append(f"- {k}: {v}")

    lines.append("\n### symbols_top\n")
    for k, v in s.get("symbols_top") or []:
      lines.append(f"- {k}: {v}")

    rs = s.get("reasoning_samples") or []
    if rs:
      lines.append("\n### reasoning_samples (前200条)\n")
      for t in rs:
        t = t.replace("\n", " ").strip()
        if t:
          lines.append(f"- {t}")

    lines.append("\n")

  with open(path, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))


def main() -> int:
  nofx_base_url = _env("NOFX_BASE_URL", "http://127.0.0.1:8080")
  # Option A: provide token directly to skip login
  token_direct_raw = _env("NOFX_TOKEN") or _env("AUTH_TOKEN")

  email = _env("NOFX_EMAIL")
  password = _env("NOFX_PASSWORD")
  otp_code = _env("NOFX_OTP_CODE")
  trader_id_only = _env("NOFX_TRADER_ID")

  # Prepare output folder first so "没生成" 这种情况不会发生
  now = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
  out_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "reports")
  os.makedirs(out_dir, exist_ok=True)
  jsonl_path = os.path.join(out_dir, f"ai_decisions_{now}.jsonl")
  md_path = os.path.join(out_dir, f"ai_decisions_{now}.md")

  try:
    session = requests.Session()

    token_direct = _normalize_token(token_direct_raw or "")
    if token_direct:
      if not _looks_like_jwt(token_direct):
        print("[export] 你提供的 NOFX_TOKEN/AUTH_TOKEN 看起来不是合法 JWT（需要形如 xxx.yyy.zzz）")
        print("[export] 将回退到交互式登录方式")
        token_direct = ""

    if token_direct:
      token, email2 = token_direct, (email or "token_login")
      print("[export] 使用 NOFX_TOKEN/AUTH_TOKEN 直接鉴权（跳过登录）")
    else:
      if not email:
        email = _prompt("请输入 NOFX 邮箱")
      if not password:
        password = getpass("请输入 NOFX 密码（输入时不会回显）: ").strip()
      if not email or not password:
        raise RuntimeError("缺少邮箱或密码")

      token, email2 = _login(session, nofx_base_url, email, password, otp_code)
      if not token:
        print("[export] 提示：登录接口未返回 JWT token，尝试使用 cookie/session 方式继续")
  except Exception as e:
    # Still write empty reports to make it obvious where to look
    _write_jsonl(jsonl_path, [])
    _write_md(md_path, f"AI 决策汇总 {now}", {})
    print("[export] 导出失败：鉴权/登录阶段出错")
    print(f"[export] 错误: {e}")
    print(f"[export] 已生成空文件用于排查: {jsonl_path}")
    print(f"[export] 已生成空文件用于排查: {md_path}")
    return 1

  try:
    traders = _get_my_traders(session, nofx_base_url, token)
  except Exception as e:
    _write_jsonl(jsonl_path, [])
    _write_md(md_path, f"AI 决策汇总 {now}", {})
    msg = str(e)
    print("[export] 拉取 /api/my-traders 失败")
    print(f"[export] 错误: {msg}")
    if "http=401" in msg or " 401 " in msg or "http=401" in msg.lower() or "http=401" in msg.replace(" ", ""):
      print("[export] 可能原因：token 过期/复制错误（尤其是带了引号、Bearer 前缀、或复制不完整）")
      print("[export] 建议：从网页端 F12 -> Application -> Local Storage -> auth_token 重新复制")
      print("[export] 或者不用 token，直接运行脚本走交互式登录")
      print("[export] 另外：如果你的前端是通过 cookie/session 登录（没有 auth_token），请设置 NOFX_BASE_URL=http://127.0.0.1:3000 再试")
    print(f"[export] 已生成空文件: {jsonl_path}")
    print(f"[export] 已生成空文件: {md_path}")
    return 4

  trader_ids: List[str] = []
  if trader_id_only:
    trader_ids = [trader_id_only]
  else:
    for t in traders:
      tid = str(t.get("trader_id") or "").strip()
      if tid:
        trader_ids.append(tid)

  if not trader_ids:
    _write_jsonl(jsonl_path, [])
    _write_md(md_path, f"AI 决策汇总 {now}", {})
    print("[export] 未找到 trader_id：请在网页端先创建 trader，或设置 NOFX_TRADER_ID")
    print(f"[export] 已生成空文件: {jsonl_path}")
    print(f"[export] 已生成空文件: {md_path}")
    return 2

  all_records: List[Dict[str, Any]] = []
  summary_by_trader: Dict[str, Dict[str, Any]] = {}

  print(f"[export] logged in: {email2}")
  for tid in trader_ids:
    print(f"[export] fetching decisions for trader_id={tid} ...")
    records = _fetch_decisions_all(session, nofx_base_url, token, tid)
    for r in records:
      # annotate for later merge
      if isinstance(r, dict) and "trader_id" not in r:
        r["trader_id"] = tid
    all_records.extend(records)
    summary_by_trader[tid] = _summarize(records)

  try:
    _write_jsonl(jsonl_path, all_records)
    _write_md(md_path, f"AI 决策汇总 {now}", summary_by_trader)
  except Exception as e:
    print("[export] 写文件失败（可能是权限/路径问题）")
    print(f"[export] 错误: {e}")
    return 3

  print(f"[export] wrote: {jsonl_path}")
  print(f"[export] wrote: {md_path}")
  if not all_records:
    print("[export] 提示：拉到的决策记录为 0 条（可能 trader 还没跑过周期，或账号下无决策日志）")
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
