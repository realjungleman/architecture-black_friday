#!/bin/bash
set -eu

for ((i = 0; i < 1000; i++)); do
  curl -fsS -o /dev/null -H 'Content-Type: application/json' \
    -d "{\"userId\":$i,\"age\":$i,\"name\":\"ly$i\"}" \
    "http://localhost:8080/helloDoc/users"
done
