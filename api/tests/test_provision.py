import re
from uuid import uuid4

import anyio
import pytest

from app.provision import NO_GPU, FakeProvisioner, ProvisionError, Spec


def spec(kind: str, size: str, name: str = "agt-web") -> Spec:
    return Spec(kind, size, name, "northeurope", uuid4())


def test_the_fake_keeps_what_it_made_in_memory_and_fails_when_told() -> None:
    fake, asked = FakeProvisioner(), spec("server", "B1")
    made = anyio.run(fake.create, asked)
    assert fake.running == {made: asked}
    anyio.run(fake.delete, made)
    anyio.run(fake.delete, made)
    assert fake.running == {}
    with pytest.raises(ProvisionError, match=re.escape(NO_GPU)):
        anyio.run(fake.create, spec("gpu", "NC4as_T4_v3"))
    fake.fail_with = "No capacity."
    with pytest.raises(ProvisionError, match=r"No capacity\."):
        anyio.run(fake.create, spec("server", "B1"))
