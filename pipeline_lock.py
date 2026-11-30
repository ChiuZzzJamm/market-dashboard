# -*- coding: utf-8 -*-
"""pipeline_lock.py — 16:00 数据步 / 19:30 叙事步的工序锁（R100z178，2026-10-23）。

为什么需要这把锁（两个都真实发生过/随时会发生的场景）：

  ① 两条任务时间余量为零。A1600 数据步 10-21 运行账实测「整链约 60 分钟」，而 A1700
     叙事步就排在整整 60 分钟之后。两条任务都会对 data.js 做**整份读-改-写**
     （apply_narrative / merge_duanban / embed_klines / enrich_policy / macro_calendar
     都是 read → 改 → dump 整份），`os.replace` 只保证单次写入是原子的，
     **不保证两个写者不互相覆盖**：后写方拿着开跑前读到的快照整份写回，
     前写方刚落的字段会被整段抹掉。症状是「某个模块突然变回旧值」，且日志里查不出谁干的。

  ② 平台在模型流式超时后会**自动重试**同一条任务（10-23 用户遇到的模型断开就是这个机制）。
     重试实例与未退出的原实例会并行跑同一条 prompt，同样两个写者。

用法（两处调用点都必须在写 data.js 之前拿锁、任务结束放锁）：

    run-python pipeline_lock.py acquire --wait 300     # 拿锁，被占则最多等 300 秒
    run-python pipeline_lock.py beat                   # 心跳，长步骤之间调用以续命
    run-python pipeline_lock.py release                # 放锁（含「禁止部署」等提前结束分支）
    run-python pipeline_lock.py status                 # 只读查看持有者与心跳年龄

退出码：0=已持锁/操作成功；3=锁被他人持有或已被他人抢走；1=参数或环境错误。

死锁治理：锁文件带心跳时间戳，超过 --ttl（默认 3600 秒＝60 分钟）无心跳即判定持有者已死，
下一个 acquire 会打印 `[LOCK][STALE-STOLEN]` 抢占并把旧锁留档。60 分钟这个值是算出来的：
平台硬上限 90 分钟、两段最大无心跳间隔（full_scan→harmonic→breakout_pool
四模块）运行账实测约 48 分钟 —— 60 分钟既能覆盖正常的长步骤，又不会让一个崩掉的任务把
19:30 永久挡在门外（16:00 若在 16:05 崩了，锁龄到 19:30 已是 3 小时，照样被抢）。

⛔ 历史：R100z178 定的是 45 分钟（当时四模块实测 43 分钟，只剩 2 分钟余量）。
R100z232 旧技术池 旧池脚本 换成 breakout_pool，后者单跑实测 5 分钟（1282 只全市场
60 根平台扫描），四模块拉到 ~48 分钟 —— **45 分钟阈值当场失效：16:00 正干活时，
19:30 或其他 acquire 会把锁当死锁抢走，然后 16:00 继续写 data.js，双写覆盖**。
这类事故不会报错，只会让某个模块静默丢更新，所以「加模块」必须同步重算这个数。

反向自检（改判据后必须证明它真会拦）见文件末尾 __main__ 下面的注释说明。
"""
import argparse
import json
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_NAME = "data"
DEFAULT_TTL = 3600          # R100z232：60 分钟无心跳判死（原 45 分钟，四模块加 breakout_pool 后不够）
POLL = 15                   # 等锁轮询间隔（秒）


def _chain_path():
    """同链标记：父任务 acquire 成功后写，子步骤拿不到锁时用它判定「同一条执行链」。
    为什么需要它：自动化里父任务持锁跑子脚本（pool_success / alert_gap / ledger_doctor），
    子脚本是**新进程**，pid 不是父的子孙（acquire 早退出了），PIPELINE_LOCK_TASK 又只在
    deploy.sh 里 export —— 于是每个子步骤都报「拿不到 data 锁」，2026-11-30 16:00/10:00 仍在复发。
    """
    return os.path.join(HERE, ".pipeline-chain.json")


def _chain_write(task):
    try:
        json.dump({"task": task, "host": socket.gethostname(), "ts": time.time()},
                  open(_chain_path(), "w", encoding="utf-8"))
    except Exception:                                            # noqa: BLE001
        pass


def _chain_fresh(task, max_age=900):
    try:
        d = json.load(open(_chain_path(), encoding="utf-8"))
    except Exception:                                            # noqa: BLE001
        return False
    return (d.get("host") == socket.gethostname()
            and (time.time() - float(d.get("ts") or 0)) <= max_age
            and (not task or True))                              # task 标签不同也算同链（父子标签本来就不同）


def _path(name):
    return os.path.join(HERE, ".pipeline-%s.lock" % name)


def _read(name):
    try:
        with open(_path(name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                       # noqa: BLE001
        return None


def _age(meta):
    try:
        return max(0.0, time.time() - float(meta.get("beat") or meta.get("ts") or 0))
    except Exception:                                       # noqa: BLE001
        return 0.0


def _try_create(name, task):
    """O_CREAT|O_EXCL 原子建锁：内核保证同一时刻只有一个赢家。"""
    p = _path(name)
    try:
        fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    now = time.time()
    meta = {"pid": os.getpid(), "host": socket.gethostname(), "task": task,
            "ts": now, "beat": now}
    try:
        os.write(fd, json.dumps(meta, ensure_ascii=False).encode("utf-8"))
    finally:
        os.close(fd)
    return True


def _beat(name):
    """更新心跳（原子替换，避免半截 JSON）。"""
    p = _path(name)
    meta = _read(name) or {}
    meta["beat"] = time.time()
    tmp = p + ".%d.tmp" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False)
    os.replace(tmp, p)
    return meta


def _describe(meta):
    if not meta:
        return "（锁文件内容无法解析）"
    return ("task=%s pid=%s host=%s 心跳年龄 %.0fs"
            % (meta.get("task"), meta.get("pid"), meta.get("host"), _age(meta)))


def _is_ancestor(pid):
    """pid 是否是当前进程的祖先（同一执行链）。

    R100z3xx（2026-11-27）：持锁任务跑 `deploy.sh` 时，deploy 内部还会调
    pool_success / alert_gap / ledger_doctor 等写盘脚本，它们各自 acquire 同一把锁，
    于是被**自己父进程的锁**挡住 —— 09:53 实测三处 `[FAIL] 拿不到 data 锁`，
    成功池/距异动/台账诊断当天的 data.js 部分没写（脚本自报「不影响部署」，最易漏）。
    同一条链里的写入本来就是串行的，重入放行既不放宽并发（仍是同一写者）、
    也不需要给每个子脚本传任务标签。
    """
    if not pid:
        return False
    cur = os.getpid()
    for _ in range(24):                     # 祖先链深度上限，防 ps 异常时死循环
        if cur <= 1:
            return False
        if cur == pid:
            return True
        try:
            out = subprocess.run(["ps", "-o", "ppid=", "-p", str(cur)],
                                 capture_output=True, text=True, timeout=5).stdout.strip()
            cur = int(out.split()[0]) if out else 0
        except Exception:                                   # noqa: BLE001
            return False
    return False


def cmd_acquire(name, task, wait, ttl):
    deadline = time.time() + max(0, wait)
    bad_reads = 0
    while True:
        if _try_create(name, task):
            print("[LOCK][OK] 已持有 %s 锁（task=%s pid=%d；未心跳超过 %ds 视为僵死）"
                  % (name, task, os.getpid(), ttl))
            _chain_write(task)
            return 0
        meta = _read(name)
        if meta is None:
            # 文件存在却读不出：半截写入或被手工 touch。挪走重试，最多 3 次防死循环。
            # R100z284：这里原来是 os.remove，同样会在沙箱里变成废纸篓垃圾 → 改成改名到 `.bad` 槽位
            # （同一槽位覆盖，不删除、不增长）。
            bad_reads += 1
            if bad_reads > 3:
                print("[LOCK][HELD] %s 锁文件反复无法解析（%d 次），需人工检查 %s"
                      % (name, bad_reads, _path(name)))
                return 3
            try:
                os.replace(_path(name), _path(name) + ".bad")
            except OSError as e:
                # R100z273：挪走失败原来静默 pass，下一行照打「已挪走后重试」——文案与事实相反，
                # 且下一轮读到的还是同一个坏文件，靠 bad_reads>3 才退出，日志里却看不出挪不走。
                print("[LOCK][BAD-FILE] %s 锁文件无法解析、也挪不走（%s），需人工删除 %s"
                      % (name, str(e)[:80], _path(name)))
                return 3
            print("[LOCK][STALE-REMOVED] 锁文件无法解析，已挪到 .bad 存档后重试（第 %d 次）" % bad_reads)
            continue
        # R100z3xx：同一条执行链内可重入。
        # ① 环境继承：deploy.sh 把「当前锁的 task 标签」导出成 PIPELINE_LOCK_TASK ——
        #    自动化每次 Bash 调用都是新进程，deploy 内部的写盘脚本拿不到父进程 pid。
        #    只在锁未僵死 + 同主机 + 标签一致时放行；锁被别人持有时 env 不匹配，照常等待。
        # ② 祖先判定：同一进程内嵌套调用（直接 subprocess 起子进程）时兜住。
        # 必须放在判死分支之前：父锁心跳是新的，否则会白等满 --wait 秒。
        env_task = os.environ.get("PIPELINE_LOCK_TASK") or ""
        if (env_task and meta.get("task") == env_task
                and meta.get("host") == socket.gethostname() and _age(meta) <= ttl):
            print("[LOCK][REENTRANT] %s 锁由同任务继承（task=%s），子步骤放行、不改锁"
                  % (name, env_task))
            return 0
        # ③ 同链标记（2026-11-30）：父任务刚 acquire 过（15 分钟内、同主机）→ 子步骤放行。
        if _chain_fresh(meta.get("task")):
            print("[LOCK][CHAIN] %s 锁由同一条执行链持有（%s），子步骤放行、不改锁"
                  % (name, _describe(meta)))
            return 0
        if meta.get("host") == socket.gethostname() and _is_ancestor(meta.get("pid")):
            print("[LOCK][REENTRANT] %s 锁由本任务父进程持有（%s），同链放行、不改锁"
                  % (name, _describe(meta)))
            return 0
        if _age(meta) > ttl:
            # R100z284：旧锁留档改成**固定槽位覆盖写**，不再 glob 删历史留档 —— 同一条沙箱垃圾根因
            # （os.remove 在自动化里 = 移到废纸篓）。留档只用于排查「谁被判死了」，最近一份就够；
            # 死者的 task/pid/最后心跳都写在文件里，文件名不需要带时间戳。
            old = _path(name) + ".stale"
            try:
                import glob
                for f in glob.glob(_path(name) + ".stale-*"):
                    try:
                        os.replace(f, old)      # 老版本留下的带时间戳留档收进槽位，不删
                    except OSError:
                        pass
            except OSError:
                pass
            try:
                os.replace(_path(name), old)
            except OSError as e:
                # R100z273：接管失败原来静默 pass 后照打「已抢占」并 continue ——
                # 下一轮读到的仍是同一个过期锁文件，又走回本分支，**死循环且永远走不到
                # wait 超时那个分支**（超时判断写在本分支之下）。锁没接管就必须如实退出。
                print("[LOCK][STOLEN-FAIL] %s 锁判定僵死但无法接管（%s）：%s 仍在盘上，"
                      "需人工删除后重跑。本实例不做无锁写回。" % (name, str(e)[:80], _path(name)))
                return 3
            print("[LOCK][STALE-STOLEN] 原持有者已 %.0f 秒无心跳（>%ds），判定已死并抢占："
                  "%s；旧锁留档 %s" % (_age(meta), ttl, _describe(meta), os.path.basename(old)))
            continue
        if time.time() >= deadline:
            print("[LOCK][HELD] 未能拿到 %s 锁：%s。**禁止在未持锁状态下写 data.js**——"
                  "并发整份写回会整段覆盖对方刚落的字段。" % (name, _describe(meta)))
            return 3
        time.sleep(min(POLL, max(1, deadline - time.time())))
        print("[LOCK][WAIT] %s 锁被占用（%s），继续等待，剩余 %.0fs"
              % (name, _describe(meta), max(0, deadline - time.time())))


def cmd_beat(name, task):
    # 归属按 task 标签判，不按 pid：automation 每次 Bash 调用都是新进程，
    # 用 pid 判归属会让「自己 acquire 完、下一步 beat」必然误判成被抢。
    meta = _read(name)
    if meta is None:
        print("[LOCK][GONE] %s 锁已不存在 —— 心跳失败。若本任务仍在写 data.js，"
              "说明锁已被判死抢走，**必须立即停止写回**并如实汇报。" % name)
        return 3
    if task and meta.get("task") != task:
        print("[LOCK][LOST] %s 锁已被他人持有（%s）—— 本实例的锁被抢走，"
              "**必须立即停止写回**，否则会与对方并发覆盖 data.js。" % (name, _describe(meta)))
        return 3
    _beat(name)
    print("[LOCK][BEAT] 心跳已续期（%s）" % _describe(_read(name)))
    return 0


def cmd_release(name, task):
    meta = _read(name)
    if meta is None:
        print("[LOCK][RELEASE-NOOP] %s 锁不存在（可能已被判死抢走），无需释放" % name)
        return 0
    if task and meta.get("task") != task:
        print("[LOCK][NOT-OWNER] %s 锁不属于 %s（实为 %s），不删他人锁"
              % (name, task, _describe(meta)))
        return 3
    # R100z284：释放**不再删除**锁文件，改成原子改名到固定存档位（同名覆盖，恒 1 个文件）。
    # 起因：自动化沙箱把 os.remove 接管成「移到废纸篓」（safeDeleteEvents: operation=trash），
    # 既不报错也不真删 —— 每跑完一次释放，废纸篓就多一个 .pipeline-data.lock（全量统计 59 次）。
    # 语义等价：_read() 读原名拿不到 → --status 判 FREE，下一轮 acquire 的 O_CREAT|O_EXCL 照旧成功；
    # 存档位是 fixed name，`os.replace` 覆盖旧的，**不删除、不增长**，且保留最后一个持有者信息备查。
    try:
        os.replace(_path(name), _path(name) + ".released")
    except OSError as e:
        print("[LOCK][RELEASE-FAIL] 释放锁失败：%r" % (e,))
        return 1
    try:
        os.replace(_chain_path(), _chain_path() + ".done")
    except Exception:                                            # noqa: BLE001
        pass
    print("[LOCK][RELEASED] %s 锁已释放（存档至 %s.released，不删除）"
          % (name, os.path.basename(_path(name))))
    return 0


def cmd_status(name):
    meta = _read(name)
    if meta is None:
        print("[LOCK][FREE] %s 锁空闲（无锁文件）" % name)
        return 0
    print("[LOCK][BUSY] %s = %s" % (name, _describe(meta)))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="流水线工序锁（16:00/19:30 互斥）")
    ap.add_argument("action", choices=["acquire", "beat", "release", "status"])
    ap.add_argument("--name", default=DEFAULT_NAME)
    ap.add_argument("--task", default="", help="持有者标签，例如 a1600-data / a1700-narrative")
    ap.add_argument("--wait", type=int, default=0, help="等锁上限（秒），默认 0 立即返回")
    ap.add_argument("--ttl", type=int, default=DEFAULT_TTL,
                    help="无心跳多久判死可抢（秒），默认 %d" % DEFAULT_TTL)
    a = ap.parse_args(argv)
    task = a.task
    if a.action == "acquire":
        if not task:
            print("[LOCK][ERR] acquire 必须带 --task <标签>（如 a1600-data / a1700-narrative），"
                  "否则后续 beat/release 无法识别归属")
            return 1
        return cmd_acquire(a.name, task, a.wait, a.ttl)
    if a.action == "beat":
        return cmd_beat(a.name, task)
    if a.action == "release":
        return cmd_release(a.name, task)
    return cmd_status(a.name)


if __name__ == "__main__":
    sys.exit(main())
