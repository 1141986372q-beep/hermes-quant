"""
代理管理器 v3.0 — ProxySession 批量会话 + ProxyGuard 可重入守卫

设计原则：
1. Python 进程内走代理只需设置 HTTP_PROXY/HTTPS_PROXY 环境变量，
   不需要改 Windows 系统注册表 → 不污染浏览器/系统其他应用。
2. ProxySession: 批量任务（如 daily_run 深扫60只）开一次代理，
   内部所有 ProxyGuard 调用自动复用，任务结束统一关闭。
3. ProxyGuard: 兼容独立调用（无会话时自行开关），会话内只计数不开关。

用法:
    # 批量会话（推荐）
    with ProxySession():
        for sym in watchlist:
            scan_stock(sym)   # 内部 Yahoo/Wiki 自动走代理

    # 独立调用（保持向后兼容）
    with ProxyGuard():
        fetch_yahoo(symbol)
"""
import os
import subprocess
import time
import socket

PROXY_HOST = 'http://127.0.0.1:7890'
CLASH_DIR = 'F:/Clash.for.Windows-0.20.16-ikuuu'
CLASH_EXE = os.path.join(CLASH_DIR, 'Clash for Windows.exe')

# 会话与嵌套状态
_session_depth = 0            # ProxySession 深度（>0 表示批量会话中）
_nesting_depth = 0            # ProxyGuard 嵌套深度
_clash_start_attempted = False  # 进程内只尝试启动一次 Clash
_session_proxy_on = False     # 当前会话是否成功开启代理


def _is_port_open(port=7890):
    """检查端口是否在监听"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.5)
        result = s.connect_ex(('127.0.0.1', port))
        s.close()
        return result == 0
    except Exception:
        return False


def _get_proxy_state():
    """检查系统代理状态 (Windows)"""
    try:
        result = subprocess.run(
            ['powershell', '-Command',
             "(Get-ItemProperty -Path 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings').ProxyEnable"],
            capture_output=True, text=True, timeout=5
        )
        return result.stdout.strip() == '1'
    except Exception:
        return bool(os.environ.get('HTTP_PROXY'))


def _kill_clash():
    """强制杀掉 Clash 进程"""
    try:
        # 方法1: 按进程名杀
        subprocess.run(
            ['powershell', '-Command',
             "Get-Process -Name 'Clash for Windows' -ErrorAction SilentlyContinue | Stop-Process -Force"],
            capture_output=True, timeout=10
        )
        # 方法2: 杀掉占用 7890 端口的进程
        subprocess.run(
            ['powershell', '-Command',
             "$p = (Get-NetTCPConnection -LocalPort 7890 -ErrorAction SilentlyContinue).OwningProcess; "
             "if ($p) { Stop-Process -Id $p -Force }"],
            capture_output=True, timeout=10
        )
    except Exception:
        pass


def _start_clash():
    """启动 Clash"""
    try:
        subprocess.Popen(
            [CLASH_EXE],
            cwd=CLASH_DIR,
            creationflags=subprocess.DETACHED_PROCESS | 0x00000008,  # DETACHED + CREATE_NO_WINDOW
        )
        # 等待端口就绪（最多等 10 秒）
        for _ in range(20):
            if _is_port_open(7890):
                return True
            time.sleep(0.5)
        return False
    except Exception:
        return False


def _ensure_clash_running() -> bool:
    """确保 Clash 运行，返回端口是否就绪。进程内只尝试启动一次。"""
    global _clash_start_attempted
    if _is_port_open(7890):
        return True
    if not _clash_start_attempted:
        _clash_start_attempted = True
        _start_clash()
        time.sleep(0.5)
    return _is_port_open(7890)


def _set_system_proxy_off():
    """显式关闭 Windows 系统代理注册表（Clash 启动时会自动写入，必须清理）"""
    try:
        subprocess.run(
            ['powershell', '-Command',
             "Set-ItemProperty -Path 'HKCU:\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings' "
             "-Name ProxyEnable -Value 0"],
            capture_output=True, timeout=5
        )
    except Exception:
        pass


def _set_env_proxy(enable: bool):
    """设置/清除进程内代理环境变量（不触碰系统注册表）"""
    if enable:
        os.environ['HTTP_PROXY'] = PROXY_HOST
        os.environ['HTTPS_PROXY'] = PROXY_HOST
    else:
        os.environ.pop('HTTP_PROXY', None)
        os.environ.pop('HTTPS_PROXY', None)
        os.environ.pop('http_proxy', None)
        os.environ.pop('https_proxy', None)


class ProxySession:
    """批量代理会话：开一次代理，内部所有模块复用，结束统一关闭。

    用于需要大量外部请求的场景（如 daily_run 深扫 60 只的消息面+Yahoo），
    避免每只股票反复启动/关闭 Clash 和代理。
    """

    def __init__(self, force_close: bool = True):
        self._force_close = force_close

    def __enter__(self):
        global _session_depth, _session_proxy_on
        if _session_depth == 0:
            ok = _ensure_clash_running()
            if ok:
                _set_env_proxy(True)
                _session_proxy_on = True
            else:
                _session_proxy_on = False
        _session_depth += 1
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        global _session_depth, _session_proxy_on
        _session_depth -= 1
        if _session_depth == 0:
            _set_env_proxy(False)
            _set_system_proxy_off()  # Clash 启动时写了注册表，必须清理
            if self._force_close and _session_proxy_on:
                _kill_clash()
                for _ in range(5):
                    if not _is_port_open(7890):
                        break
                    time.sleep(0.3)
                else:
                    _kill_clash()
            _session_proxy_on = False
        return False


class ProxyGuard:
    """可重入上下文管理器：嵌套调用时只有最外层负责开关。

    - 在 ProxySession 会话内：只计数，不重复开关（复用会话代理）
    - 独立调用（无会话）：自行启动 Clash + 设置代理，退出时关闭

    用法:
        with ProxyGuard():            # depth 0→1: 启动 Clash
            with ProxyGuard():        # depth 1→2: 什么都不做
                ...
            # depth 2→1: 什么都不做
        # depth 1→0: 关闭 Clash
    """

    def __init__(self, timeout: float = 30, force_close: bool = True):
        self._timeout = timeout
        self._force_close = force_close

    def __enter__(self):
        global _nesting_depth, _session_depth, _session_proxy_on
        self._proxy_active = False
        # 会话内复用，不重复开关
        if _session_depth > 0:
            if _session_proxy_on:
                self._proxy_active = True
            _nesting_depth += 1
            return self
        if _nesting_depth == 0:
            # 独立模式：自行启动 Clash + 开代理
            ok = _ensure_clash_running()
            if ok:
                _set_env_proxy(True)
                self._proxy_active = True
        _nesting_depth += 1
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        global _nesting_depth, _session_depth
        _nesting_depth -= 1
        if _nesting_depth == 0 and _session_depth == 0:
            _set_env_proxy(False)
            _set_system_proxy_off()  # Clash 启动时写了注册表，必须清理
            if self._force_close:
                _kill_clash()
                for _ in range(5):
                    if not _is_port_open(7890):
                        break
                    time.sleep(0.3)
                else:
                    _kill_clash()
        return False


def ensure_proxy_off():
    """确保代理已关闭（用于不需要代理的模块）"""
    _set_env_proxy(False)


def ensure_proxy_on():
    """确保代理已开启"""
    ok = _ensure_clash_running()
    if ok:
        _set_env_proxy(True)
    return ok
