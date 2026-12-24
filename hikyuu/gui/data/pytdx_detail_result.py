"""A detail job ends only after its database writes and both connections close."""
from hikyuu.data.pytdx_bar_checks import PartialImport


class ProgressBar:
    def __init__(self, src):
        self.src = src
        self.last = -1

    def __call__(self, cur, total):
        value = min(99, (cur + 1) * 100 // max(1, total))
        if value != self.last:
            self.last = value
            self.src.queue.put([self.src.task_name, self.src.market, self.src.ktype, value, 0])


def run_detail(task, api_factory, setup, capture):
    task.status = "running"
    api = connection = None
    result = dict(ok=False, written=0, detail="导入子进程没有完成")
    label = f"{task.market} {task.ktype}"
    phase = "初始化"
    try:
        capture(task.log_queue)
        phase = "连接行情库"
        connection, importer = task._open()
        phase = "连接行情服务器"
        setup(task.setup_cmd3_version)
        api = api_factory()
        if not api.connect(task.ip, task.port):
            raise ConnectionError()
        phase = "接收和写入"
        count = importer(connection, task.market, task.quotations, api,
                         task.dest_dir, max_days=task.max_days, progress=ProgressBar(task))
        if type(count) is not int or count < 0:
            raise ValueError()
        result = dict(ok=True, written=count, detail=getattr(api, "_detail_summary", ""),
                      pending=getattr(api, "_detail_pending", []))
    except PartialImport as exc:
        result.update(written=exc.written, detail=str(exc))
    except Exception as exc:
        result["detail"] = f"{label} {phase}失败 {type(exc).__name__}"
    finally:
        for name, item in (("行情", api), ("数据库", connection)):
            if item is None:
                continue
            try:
                item.close()
            except Exception as exc:
                result["ok"] = False
                result["detail"] += f" {label} 关闭{name}连接失败 {type(exc).__name__}"
        task.status = 'finished' if result["ok"] else 'failed'
        if result["ok"] and result.get("pending"):
            task.status = 'pending'
        task.queue.put([task.task_name, task.market, task.ktype, None, result])
        if not result["ok"]:
            task.logger.error(result["detail"])
