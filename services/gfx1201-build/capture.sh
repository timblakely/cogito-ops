#!/bin/sh
set -u
set +e
name=$1
shift
"$@" > "/artifacts/$name.log" 2>&1
printf '%s\n' "$?" > "/artifacts/$name.exit"
exit 0
