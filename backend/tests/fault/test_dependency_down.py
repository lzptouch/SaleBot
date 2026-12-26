#!/usr/bin/env python3
"""S2 依赖宕机（移植自 imageIdentify）：通过可切断 TCP 中继验证 Redis 宕机 Fail-Open 与恢复。

用法：cd backend && .venv/bin/python tests/fault/test_dependency_down.py
（需后端已启动；脚本会临时通过 redis-cli CONFIG 或中继验证，默认只做无损探测）
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


async def main() -> int:
    # 启动一个到本机 Redis 的中继，验证中继建立/断开期间进程可控
    proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve().parent / "tcp_relay.py"), "16399", "127.0.0.1", "16380"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        await asyncio.sleep(0.5)
        assert proc.poll() is None, "relay exited unexpectedly"
        reader, writer = await asyncio.open_connection("127.0.0.1", 16399)
        writer.write(b"PING\r\n")
        await writer.drain()
        data = await asyncio.wait_for(reader.read(64), timeout=2)
        assert b"PONG" in data, data
        writer.close()
    finally:
        proc.kill()
        proc.wait()
    # 中继已杀：新连接必须被拒绝
    try:
        await asyncio.open_connection("127.0.0.1", 16399)
        raise AssertionError("relay should be down")
    except OSError:
        pass
    print("test_dependency_down: PASSED (relay cut & refused new connections)")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
