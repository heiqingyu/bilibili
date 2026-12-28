#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""bilibili 每日任务精简钉钉通知（GitHub Actions 版）：账号 / 会员 / 结果 / 当前经验与增量 / B币(硬币)余额与变化 / 关键异常。
用法: bili_notify.py <任务名> <日志文件绝对路径> [退出码]
环境变量: DD_BOT_TOKEN / DD_BOT_SECRET（加签钉钉机器人）

基于青龙版 bili_notify.py 适配：
- 日志由标准输出重定向生成（没有青龙壳的「耗时 N 秒」行时，自动用日志时间戳推算）
- 状态文件仍放脚本同目录，由 workflow 提交回仓库，实现跨天对比

经验值说明（2026-12-07 修正）：
  旧版把「经验+N √」出现的**次数**当成经验值（3 次 → 显示 +3），是错的。
  现在改为把 N 求和（登录+5、播放+5、分享+5 → +15），并单独显示日志里的
  「当前经验」与「硬币余额」，再用状态文件与上次运行对比得到变化量。
"""
import sys
import re
import os
import json
import time
import hmac
import hashlib
import base64
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# 状态文件按任务名分别记录，避免 daily / daily_31 等任务互相串扰
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.bili_notify_state.json')


def _strip_ts(line):
    """去掉 [HH:MM:SS INF] 之类的日志前缀。"""
    return re.sub(r'^\[\d{2}:\d{2}:\d{2}\s+[A-Z]+\]\s*', '', line).strip()


def load_state():
    try:
        with open(STATE_FILE, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def save_state(state):
    try:
        # 先删再写：兼容本机/部分环境下覆盖写被拒绝的情况
        if os.path.exists(STATE_FILE):
            os.remove(STATE_FILE)
        with open(STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False)
    except Exception as e:
        print(f"bili_notify: 状态写入失败（不影响推送） {e}")


def extract(log_path, exit_code):
    try:
        with open(log_path, encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError:
        text = ""

    # 账号数 / 用户名
    m = re.search(r"【账号个数】\s*(\d+)\s*个", text)
    accounts = m.group(1) if m else "?"
    users = re.findall(r"【用户名】\s*(\S+)", text)
    user = "、".join(dict.fromkeys(users)) if users else "-"

    # 会员信息
    m = re.search(r"【会员类型】\s*(\S+)", text)
    member_type = m.group(1) if m else ""
    m = re.search(r"【会员状态】\s*(\S+)", text)
    member_status = m.group(1) if m else ""

    # 当前经验 / 硬币余额（B站俗称 B币）
    m = re.search(r"【当前经验】\s*(\d+)", text)
    exp_current = int(m.group(1)) if m else None
    m = re.search(r"【硬币余额】\s*([\d.]+)", text)
    coin = float(m.group(1)) if m else None

    # 本次任务经验增量：把每行「经验+N」的 N 求和（而不是数出现次数）
    exp_gain = 0
    exp_items = []
    for raw in text.splitlines():
        line = _strip_ts(raw)
        for val in re.findall(r"经验\+(\d+)", line):
            n = int(val)
            exp_gain += n
            # 从整行提取动作标签：按关键词归类，取不到再用「经验+」前的文字兜底
            head = line.split('经验+')[0]
            label = ''
            for kw, tag in (('登录', '登录'), ('播放', '观看'), ('观看', '观看'),
                            ('分享', '分享'), ('投币', '投币'), ('评论', '评论'),
                            ('关注', '关注'), ('签到', '签到')):
                if kw in head:
                    label = tag
                    break
            if not label:
                segs = [s for s in re.split(r'[，,、]', head) if s.strip()]
                label = (segs[-1].replace('成功', '').strip() if segs else '') or '其他'
            exp_items.append(f"{label}+{n}")
    # 合并重复标签（如多个播放任务）
    if exp_items:
        merged = []
        for item in exp_items:
            if item not in merged:
                merged.append(item)
        exp_items = merged

    # 结果判定
    raw_errs = re.findall(r"\[\d{2}:\d{2}:\d{2} ERR\]\s*(.+)", text)
    errs = [e for e in raw_errs if e.strip() and e.strip() != "[REQUEST]"]
    meaningful = [e for e in errs if any(k in e for k in ("失败", "异常", "错误", "error", "Error"))]
    if meaningful:
        errs = meaningful
    finished = "运行结束" in text or "完成 ✅" in text
    if exit_code == "0" and finished and not errs:
        result = "成功"
    elif exit_code == "0" and finished and errs:
        result = "部分完成（含异常）"
    else:
        result = "失败"

    # 耗时：优先用青龙壳的「耗时 N 秒」；没有就用日志首尾时间戳推算
    m = re.search(r"耗时\s*(\d+)\s*秒", text)
    if m:
        cost = f"{m.group(1)}秒"
    else:
        stamps = re.findall(r"\[(\d{2}):(\d{2}):(\d{2})\s+[A-Z]{3}\]", text)
        if len(stamps) >= 2:
            def _sec(t):
                return int(t[0]) * 3600 + int(t[1]) * 60 + int(t[2])
            diff = _sec(stamps[-1]) - _sec(stamps[0])
            if diff < 0:
                diff += 86400
            cost = f"{diff}秒"
        else:
            cost = "-"

    return {
        'accounts': accounts, 'user': user,
        'member_type': member_type, 'member_status': member_status,
        'exp_current': exp_current, 'exp_gain': exp_gain, 'exp_items': exp_items,
        'coin': coin, 'result': result, 'errs': errs, 'cost': cost,
    }


def build_message(task, d, prev):
    now = (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")
    lines = [f"### B站签到 · {task}", f"- 账号：{d['user']}（{d['accounts']}个）"]

    if d['member_type']:
        member = d['member_type']
        if d['member_status']:
            member += f"（状态 {d['member_status']}）"
        lines.append(f"- 会员：{member}")
    lines.append(f"- 结果：{d['result']}")

    # 当前经验 = 日志读取值 + 本次任务增量（日志里的「当前经验」是登录时读的初始值）
    exp_now = None
    if d['exp_current'] is not None:
        exp_now = d['exp_current'] + d['exp_gain']
        line = f"- 当前经验：{exp_now}"
        if d['exp_gain']:
            detail = '、'.join(d['exp_items']) if d['exp_items'] else f"+{d['exp_gain']}"
            line += f"（本次 +{d['exp_gain']}：{detail}）"
        lines.append(line)

    # 与上次运行对比的变化
    if prev:
        if exp_now is not None and prev.get('exp') is not None:
            delta = exp_now - prev['exp']
            lines.append(f"- 经验较上次：{delta:+d}")
        if d['coin'] is not None and prev.get('coin') is not None:
            delta = round(d['coin'] - prev['coin'], 1)
            lines.append(f"- B币较上次：{delta:+.1f}")
    else:
        lines.append("- 变化：首次记录，暂无对比")

    if d['coin'] is not None:
        lines.append(f"- B币（硬币）余额：{d['coin']}")

    lines.append(f"- 耗时：{d['cost']}")
    lines.append(f"- 时间：{now}")

    if d['errs']:
        e = d['errs'][0].strip()
        if len(e) > 180:
            e = e[:180] + "…"
        lines.append(f"- 异常：{e}")
    return "\n".join(lines)


def send(title, content):
    token = os.environ.get("DD_BOT_TOKEN", "").strip()
    secret = os.environ.get("DD_BOT_SECRET", "").strip()
    if not token:
        print("bili_notify: 未配置 DD_BOT_TOKEN，跳过")
        return False
    url = f"https://oapi.dingtalk.com/robot/send?access_token={token}"
    if secret and secret.upper() not in ("NO", "NONE"):
        ts = str(round(time.time() * 1000))
        sign_str = f"{ts}\n{secret}"
        hmac_code = hmac.new(secret.encode(), sign_str.encode(), digestmod=hashlib.sha256).digest()
        sign = urllib.parse.quote_plus(base64.b64encode(hmac_code).decode())
        url += f"&timestamp={ts}&sign={sign}"
    payload = {"msgtype": "markdown", "markdown": {"title": title, "text": content}}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    try:
        resp = urllib.request.urlopen(req, timeout=15)
        data = json.loads(resp.read().decode("utf-8"))
        ok = data.get("errcode") == 0
        print("bili_notify: 推送", "成功" if ok else f"失败 {data}")
        return ok
    except Exception as e:
        print(f"bili_notify: 推送异常 {e}")
        return False


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("用法: bili_notify.py <任务名> <日志路径> [退出码]")
        sys.exit(0)
    task = sys.argv[1]
    log = sys.argv[2]
    code = sys.argv[3] if len(sys.argv) > 3 else "0"
    d = extract(log, code)

    state = load_state()
    prev = state.get(task)
    meta = state.get('_meta') or {}
    today = (datetime.now(timezone.utc) + timedelta(hours=8)).strftime('%Y-%m-%d')

    # 同一天成功通知只发一次（原生 schedule 与 Cloudflare 撞车时避免重复推送）；失败照常推
    ok_result = d['result'] in ("成功", "部分完成（含异常）")
    if ok_result and meta.get('last_notify_date') == today:
        print(f"bili_notify: 今日({today})已推送过成功通知，跳过本次重复推送")
    else:
        msg = build_message(task, d, prev)
        sent_ok = send(f"B站签到 · {task}", msg)
        if ok_result and sent_ok:
            meta['last_notify_date'] = today

    # 只在成功时更新基准值，避免异常运行的脏数据污染下次对比
    if ok_result and d['exp_current'] is not None:
        exp_now = d['exp_current'] + d['exp_gain']
        state[task] = {
            'exp': exp_now,
            'coin': d['coin'],
            'date': today,
        }
        meta['last_success_date'] = today

    if meta:
        state['_meta'] = meta
    save_state(state)
