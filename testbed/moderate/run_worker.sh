#!/bin/sh
for spec in "test 150" "rand 1200" "obs 1200"; do
  set -- $spec
  python3 collect.py $1 $W $NW $2
  ip -all netns delete 2>/dev/null
  sleep 2
done
