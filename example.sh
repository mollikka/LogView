#!/usr/bin/env bash
SCRIPT_DIRECTORY="/Users/lauri.tervonen/Projects/LogView/"
PROJECT_DIRECTORY="/Users/lauri.tervonen/Projects/somethingImportant"
cd $PROJECT_DIRECTORY
pwd
{
  npm run start:service1 &
  npm run start:service2 &
  npm run start:service3 &
  wait
} 2>&1 | python3 "$SCRIPT_DIRECTORY/logview.py"
