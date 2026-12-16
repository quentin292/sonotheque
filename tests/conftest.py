import pytest

from sonotheque.library import db


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "library.db")
    yield c
    c.close()


def add_sound(conn, name, **cols):
    cols = {"path": f"C:/sons/{name}.wav", "name": name, **cols}
    keys = ",".join(cols)
    with conn:
        cur = conn.execute(f"INSERT INTO sounds({keys}) VALUES ({','.join('?' * len(cols))})", list(cols.values()))
    return cur.lastrowid
