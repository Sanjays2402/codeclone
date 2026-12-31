from types import SimpleNamespace

import huggingface_hub
import pytest
from codeclone_preprocess.tokenize import Tokenizer, _HFAdapter, build_tokenizer
from tokenizers import Tokenizer as HFTokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace


def test_build_hf_tokenizer_offline(tmp_path, monkeypatch):
    raw = HFTokenizer(WordLevel({"[UNK]": 0, "hello": 1, "world": 2}, unk_token="[UNK]"))
    raw.pre_tokenizer = Whitespace()
    path = tmp_path / "tokenizer.json"
    raw.save(str(path))
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", lambda *args, **kwargs: str(path))
    tok = build_tokenizer("example/test-tokenizer")
    assert tok.name == "example/test-tokenizer"
    assert tok.encode("hello world") == [1, 2]
    assert tok.count("hello world") == 2
    assert tok.count("") == 0
    assert tok.decode([1, 2]) == "hello world"


@pytest.mark.parametrize("result", [[1, 2], (1, 2), SimpleNamespace(ids=[1, 2])])
def test_adapter_accepts_known_results(result):
    raw = SimpleNamespace(encode=lambda text: result, decode=lambda ids: "hello world")
    tok = Tokenizer(_HFAdapter(raw), "test")
    assert tok.encode("hello world") == [1, 2]
    assert tok.count("hello world") == 2


@pytest.mark.parametrize("result", [{"input_ids": [1, 2]}, "12", ["1"], SimpleNamespace(ids={})])
def test_adapter_rejects_unknown_results(result):
    raw = SimpleNamespace(encode=lambda text: result, decode=lambda ids: "hello world")
    tok = Tokenizer(_HFAdapter(raw), "test")
    with pytest.raises(TypeError, match="Unexpected tokenizer encode result"):
        tok.count("hello world")


def test_adapter_rejects_missing_encode():
    with pytest.raises(TypeError, match="Tokenizer must provide encode and decode"):
        Tokenizer(_HFAdapter(SimpleNamespace()), "test").count("hello world")
