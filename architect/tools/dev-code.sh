#!/usr/bin/env bash
# Print the latest sign-in code that the dev app "emailed" (development only).
L="${DEV_LOG:-/tmp/claude-1000/-home-anand-Dev/b4926660-9d51-4272-a35d-9801dfe079bc/scratchpad/dev.log}"
grep "email (console)" "$L" | tail -1 | grep -o '"to": "[^"]*"\|[0-9]\{6\} is your' | tr '\n' ' '; echo
