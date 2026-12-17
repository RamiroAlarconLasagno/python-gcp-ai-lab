# tests/test_ruleset_probe.py
"""Prueba del ruleset de main: este test falla a propósito.

Vive solo en la rama prueba/test-roto. El PR que lo trae debe quedar bloqueado
porque el check "test" del CI falla. No se mergea: el PR se cierra y la rama se borra.
"""


def test_ruleset_blocks_broken_pr() -> None:
    """Falla siempre para comprobar que main rechaza un PR con tests rotos."""
    raise AssertionError(
        "PRUEBA DEL RULESET: fallo intencional. Este PR no debe poder mergearse."
    )
