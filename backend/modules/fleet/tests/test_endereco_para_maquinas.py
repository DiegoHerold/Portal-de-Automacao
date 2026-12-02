"""O endereço do comando de inscrição na outra máquina: com o Portal aberto por localhost, vai o IP desta máquina."""

from __future__ import annotations

from starlette.requests import Request

from modules.fleet.api import instancias_diretas
from modules.fleet.api.instancias_diretas import endereco_para_maquinas


def _pedido(host: str, porta: int | None, esquema: str = "http") -> Request:
    return Request({"type": "http", "scheme": esquema, "method": "POST", "path": "/api/v1/x", "query_string": b"",
                    "headers": [(b"host", (f"{host}:{porta}" if porta else host).encode())], "server": (host, porta or 80)})


class _Placa:
    def __init__(self, ip: str) -> None:
        self.ip = ip

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def connect(self, _alvo) -> None:
        pass

    def getsockname(self):
        return (self.ip, 50000)


def test_aberto_por_localhost_vai_o_ip_da_rede_com_o_mesmo_esquema_e_porta(monkeypatch) -> None:
    monkeypatch.setattr(instancias_diretas.socket, "socket", lambda *a: _Placa("192.168.1.109"))
    assert endereco_para_maquinas(_pedido("localhost", 8000)) == "http://192.168.1.109:8000"
    assert endereco_para_maquinas(_pedido("127.0.0.1", None, "https")) == "https://192.168.1.109"


def test_aberto_por_nome_ou_ip_fica_o_do_navegador(monkeypatch) -> None:
    monkeypatch.setattr(instancias_diretas.socket, "socket", lambda *a: _Placa("192.168.1.109"))
    assert endereco_para_maquinas(_pedido("portaldeautomacoes.intranet.biason.net", None, "https")) is None
    assert endereco_para_maquinas(_pedido("192.168.1.109", 8000)) is None


def test_sem_rede_fica_sem_endereco(monkeypatch) -> None:
    monkeypatch.setattr(instancias_diretas.socket, "socket", lambda *a: _Placa("127.0.0.1"))
    assert endereco_para_maquinas(_pedido("localhost", 8000)) is None

    def sem_rota(*_a):
        raise OSError("sem rota")

    monkeypatch.setattr(instancias_diretas.socket, "socket", sem_rota)
    assert endereco_para_maquinas(_pedido("localhost", 8000)) is None
