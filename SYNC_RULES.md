# 同步规则 — 两个 AI 开工前必读

## 1. 开工检查
每次开始修改文件前，运行：
```python
from quant.sync_guard import check_before_edit
print(check_before_edit(["auto_trader.py", "paper_engine.py"]))
```
如果有冲突，先看对方改了什么，不要直接覆盖。

## 2. 改完记录
每次修改文件后，运行：
```python
from quant.sync_guard import write_entry
write_entry("desktop", ["auto_trader.py"], "接入博弈引擎+Q-Learning")
# feishu bot 用 source="feishu"
```

## 3. 进度同步
每次 session 开始，运行：
```python
from quant.sync_guard import who_changed_last
print(who_changed_last())
```
了解上次谁改了什么。

## 4. 禁止操作
- 不清楚对方改动时，禁止 write_file 全量覆盖
- 禁止删 pyc 缓存（对方可能依赖）
- 修改前先 `import py_compile; py_compile.compile('file.py', doraise=True)` + `os.stat('file.py').st_size`
