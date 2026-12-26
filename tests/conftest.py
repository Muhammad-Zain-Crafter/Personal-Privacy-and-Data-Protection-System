import pytest

from samples import make_samples


@pytest.fixture(scope="session")
def folder(tmp_path_factory):
    """A folder with all the fake sample files. Tests must not change them."""
    path = tmp_path_factory.mktemp("samples")
    make_samples.make_all(path)
    return path
