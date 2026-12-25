"""A single terminal message for each pytdx quote worker."""


def run_worker(task):
    task.status = 'running'
    key = [task.task_name, task.market, task.ktype]
    try:
        count = task._import()
        if not isinstance(count, int) or count < 0:
            raise RuntimeError('未返回有效导入数量')
    except Exception as exc:
        task.status = 'failed'
        reason = f'{task.market} {task.ktype} {type(exc).__name__}: {exc}'
        task.logger.exception('行情导入失败 %s', reason)
        task.queue.put([*key, 'FAILED', reason])
    else:
        task.status = 'finished'
        task.queue.put([*key, None, count])
