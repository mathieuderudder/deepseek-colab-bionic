"""Lets the Colab CLI use a machine that you connected on the Colab website.
usage: adopt.py list | adopt.py take SESSION [endpoints to leave alone]
A 40 GB A100 is given back at once: the model runs at only a few tokens per second there."""
import sys
from colab_cli.common import state
from colab_cli.client import Shape
from colab_cli.state import SessionState

BIG_ENOUGH = ("A100", "G4", "H100")

machines = state.client.list_assignments()
if sys.argv[1] == "list":
    print("\n".join(m.endpoint for m in machines))
    sys.exit()
name, ignore = sys.argv[2], sys.argv[3:]
for m in machines:
    if m.endpoint not in ignore and m.accelerator.value in BIG_ENOUGH:
        if m.accelerator.value == "A100" and m.machine_shape != Shape.HIGH_RAM:
            state.client.unassign(m.endpoint)
            print("SMALL")
            sys.exit()
        proxy = m.runtime_proxy_info
        state.store.add(SessionState(name=name, token=proxy.token, url=proxy.url, endpoint=m.endpoint,
                                     token_expires_at=proxy.expires_at(), variant=m.variant.name,
                                     accelerator=m.accelerator.value, machine_shape=m.machine_shape.name))
        print(f"MACHINE {m.accelerator.value}")
        sys.exit()
print("none yet")
