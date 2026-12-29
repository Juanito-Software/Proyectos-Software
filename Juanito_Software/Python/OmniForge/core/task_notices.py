"""Entrega local idempotente de los resultados confirmados por la cola."""

import os
import time
from tempfile import NamedTemporaryFile


def list_notices(queue):
    with queue._connect() as db:
        rows = db.execute("""
            SELECT job_id,created_at,delivered_at,attempts,error,
                   CASE WHEN delivered_at IS NULL THEN 'pending' ELSE 'delivered' END state
            FROM task_notices ORDER BY rowid DESC LIMIT 100
        """).fetchall()
    return [dict(row) for row in rows]


def _publish(path, content):
    if path.is_file() and path.read_bytes() == content:
        return
    with NamedTemporaryFile(dir=path.parent, delete=False) as buffer:
        temporary = path.with_name(os.path.basename(buffer.name))
        try:
            buffer.write(content)
            buffer.flush()
            os.fsync(buffer.fileno())
        except BaseException:
            buffer.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        try:
            # rename en Windows y el enlace en POSIX publican sin sobrescribir.
            if os.name == "nt":
                temporary.rename(path)
            else:
                os.link(temporary, path)
        except FileExistsError:
            if path.read_bytes() != content:
                raise OSError("Existe un aviso con contenido distinto.")
    finally:
        temporary.unlink(missing_ok=True)


def deliver(queue):
    """Reintenta avisos pendientes sin tocar el estado de ejecución."""
    with queue._connect() as db:
        rows = db.execute("""
            SELECT job_id,payload FROM task_notices WHERE delivered_at IS NULL ORDER BY rowid
        """).fetchall()
    delivered = 0
    directory = queue.path.parent / "avisos"
    for row in rows:
        try:
            directory.mkdir(exist_ok=True)
            _publish(directory / f"{row['job_id']}.json", (row["payload"] + "\n").encode("utf-8"))
        except OSError as exc:
            with queue._connect() as db:
                db.execute("""
                    UPDATE task_notices SET attempts=attempts+1,error=?
                    WHERE job_id=? AND delivered_at IS NULL
                """, (str(exc),row["job_id"]))
        else:
            with queue._connect() as db:
                updated = db.execute("""
                    UPDATE task_notices SET attempts=attempts+1,error=NULL,delivered_at=?
                    WHERE job_id=? AND delivered_at IS NULL
                """, (time.time(),row["job_id"]))
                delivered += updated.rowcount
    return delivered
