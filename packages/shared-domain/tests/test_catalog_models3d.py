# SPDX-License-Identifier: AGPL-3.0-or-later
"""The 3D model's keys, its bytes check and its state machine (issue #273).

What is pinned is what three processes have to agree on without importing each
other's code: the panel writes `source_key`, the worker derives `derived_key`
from it by the token alone, and the bytes check is the one gate a browser's
content type cannot talk past.
"""

from aerset_domain.catalog_models3d import (
    ALLOWED_TYPES,
    STATUSES,
    YAW_CHOICES,
    derived_key,
    is_glb,
    source_key,
)


def test_the_source_and_the_derivative_share_the_model_folder_and_the_token() -> None:
    src = source_key("m-1", "abc")
    web = derived_key("m-1", "abc")
    assert src == "catalog/m-1/model/source-abc.glb"
    assert web == "catalog/m-1/model/web-abc.glb"
    # The worker recovers the token from the source key and nothing else.
    token = src.rsplit("source-", 1)[-1].removesuffix(".glb")
    assert derived_key("m-1", token) == web


def test_a_glb_is_recognised_by_its_magic_and_not_by_its_name() -> None:
    assert is_glb(b"glTF\x02\x00\x00\x00rest")
    assert not is_glb(b'{"asset": {"version": "2.0"}}')
    assert not is_glb(b"")


def test_the_vocabulary_is_closed() -> None:
    assert STATUSES == ("queued", "ready", "failed")
    assert YAW_CHOICES == (0, 90, 180, 270)
    assert ALLOWED_TYPES == {"model/gltf-binary": ".glb"}
