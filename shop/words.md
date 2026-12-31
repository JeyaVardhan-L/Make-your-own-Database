# Where words.bin comes from

`words.bin` holds the word vectors of the model **potion-base-2M** by the Minish Lab (Stephan Tulkens and Thomas van Dongen).

- Model: https://huggingface.co/minishlab/potion-base-2M, version `389b9f64be5aa4ae7a6bc6fe95ef20ce485ae5da`
- License: MIT, as stated on the model's page
- How it was made, according to that page: distilled from the model `BAAI/bge-base-en-v1.5`, then trained on English web texts

The model has 29,528 words and parts of words, with 64 numbers each. `make_words.py` stores every number in one byte and one factor per word, and changes nothing else.

The model was made for English. Words of other languages are often unknown or cut into parts that mean little.

If you use the model in your own work, its authors ask you to cite Model2Vec: Stephan Tulkens and Thomas van Dongen, *Model2Vec: Fast State-of-the-Art Static Embeddings*, 2024, https://github.com/MinishLab/model2vec.

## MIT license

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
