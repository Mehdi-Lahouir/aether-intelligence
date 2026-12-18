"""Local E5 service. Use the exact XLM-R tokenizer paired with the encoder."""
from threading import BoundedSemaphore

import numpy as np
import onnxruntime as ort
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from tokenizers import Tokenizer


options = ort.SessionOptions()
options.intra_op_num_threads = 3
options.inter_op_num_threads = 1
options.add_session_config_entry("session.intra_op.allow_spinning","0")
session = ort.InferenceSession("/models/e5.onnx", options, providers=["CPUExecutionProvider"])
tokenizer = Tokenizer.from_file("/models/tokenizer.json")
slots = BoundedSemaphore(2)
app = FastAPI()


class Request(BaseModel):
    input: str = Field(min_length=1,max_length=512)


def encode(value):
    ids = tokenizer.encode(value).ids
    if len(ids)>512:
        raise HTTPException(422,"Input exceeds E5 context")
    tokens = np.array([ids],dtype=np.int64)
    # One unpadded input per call. Every token participates in mean pooling.
    inputs = {"input_ids":tokens, "attention_mask":np.ones_like(tokens),
              "token_type_ids":np.zeros_like(tokens)}
    with slots:
        hidden = session.run(None,{i.name:inputs[i.name] for i in session.get_inputs()})[0]
    vector = hidden[0].mean(axis=0)
    norm = np.linalg.norm(vector)
    if vector.shape!=(384,) or not np.isfinite(norm) or norm<=0:
        raise HTTPException(503,"Invalid model output")
    return (vector/norm).tolist(),len(ids)


@app.get("/health")
def health():
    return {"status":"ok"}


@app.post("/v2/embeddings")
def embeddings(request:Request):
    vector,count = encode(request.input)
    return {"data":[{"embedding":vector}],"usage":{"prompt_tokens":count,"total_tokens":count}}
