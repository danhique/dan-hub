"""Executa o agente real para os testes. Com DANHUB_TEST_CONSENT=allow, substitui
a janela de consentimento (que exige um humano) por uma aprovação automática —
isso existe APENAS aqui nos testes, nunca no código do agente distribuído."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent"))

if os.environ.get("DANHUB_TEST_CONSENT") == "allow":
    import danhub_agent.agent as agent_mod
    import danhub_agent.screen as screen_mod
    agent_mod.ask_consent = lambda requester: (True, "Permitido (teste)")
    agent_mod.screen_support = lambda: (True, None)
    screen_mod.Indicator.show = lambda self: False

from danhub_agent.__main__ import main  # noqa: E402

main()
