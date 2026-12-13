#!/bin/sh
set -eu
cd "$(dirname "$0")"
mkdir -p models
cd models
fetch() {
  if ! echo "$3  $2" | shasum -a 256 -c - 2>/dev/null; then
    curl --retry 3 -fsSL "https://huggingface.co/$1" -o "$2.part"
    echo "$3  $2.part" | shasum -a 256 -c -
    mv "$2.part" "$2"
  fi
}
base=Xenova/bge-m3/resolve/4de13258303883538bd53b696b452bf8099f0858
fetch "$base/tokenizer.json" tokenizer.json 6710678b12670bc442b99edc952c4d996ae309a7020c1fa0096dd245c2faf790
fetch "$base/onnx/model_quantized.onnx" embed.onnx 0826f8c1ab9edf1801db86c61919d4d108e8bfc0b809ec823ad366882ff0b77d
base=arnauld-a/bge-reranker-v2-m3-onnx-quant-v2/resolve/9c4b71a8fe0cd5e8b88df21767b81ff815949b1e
fetch "$base/tokenizer.json" rank.json 8bf8afbfd11306bd872018c53bfdf2e160a56f8edbcf49933324404791c148d3
fetch "$base/model_quant.onnx" rank.onnx f9262f907e8851dc22d2a592314620bffdc650143f05654b1f53aa0c731356a8
