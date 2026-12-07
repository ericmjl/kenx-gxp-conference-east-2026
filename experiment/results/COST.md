# Token cost — GLM-5.4 via Z.ai, four questions per arm

Price used: $0.6/1M input, $2.2/1M output.

| arm | llm calls | prompt tok | completion tok | total tok | cost (USD) | wall time |
|---|---|---|---|---|---|---|
| baseline | 4 | 320 | 1,764 | 2,084 | $0.004 | 30s |
| grep | 36 | 343,709 | 9,195 | 352,904 | $0.226 | 182s |
| graph | 33 | 172,478 | 10,459 | 182,937 | $0.126 | 199s |
| hybrid | 28 | 155,365 | 6,003 | 161,368 | $0.106 | 127s |

## Per question (total tokens · tools used)

**Q1**
- baseline: 383 tok · {}
- grep: 24,157 tok · {'rg': 7, 'cat': 1}
- graph: 33,368 tok · {'kg_entity': 2, 'kg_retrieve': 2, 'kg_query': 6, 'kg_review': 1}
- hybrid: 14,535 tok · {'rg': 2, 'kg_entity': 1, 'kg_query': 2}

**Q2**
- baseline: 416 tok · {}
- grep: 145,863 tok · {'rg': 11, 'cat': 9}
- graph: 98,215 tok · {'kg_retrieve': 2, 'kg_review': 1, 'kg_query': 17, 'kg_entity': 1}
- hybrid: 112,704 tok · {'kg_retrieve': 1, 'rg': 6, 'kg_query': 15, 'kg_entity': 2, 'cat': 1}

**Q3**
- baseline: 784 tok · {}
- grep: 6,191 tok · {'rg': 2, 'cat': 1}
- graph: 36,715 tok · {'kg_retrieve': 1, 'kg_query': 12, 'kg_entity': 2, 'kg_review': 1}
- hybrid: 15,081 tok · {'rg': 2, 'kg_retrieve': 1, 'kg_entity': 1, 'kg_query': 2}

**Q4**
- baseline: 501 tok · {}
- grep: 176,693 tok · {'rg': 25, 'cat': 3}
- graph: 14,639 tok · {'kg_entity': 1, 'kg_review': 1, 'kg_query': 4}
- hybrid: 19,048 tok · {'kg_entity': 1, 'kg_retrieve': 1, 'kg_query': 2, 'rg': 1, 'cat': 2, 'kg_review': 1}
