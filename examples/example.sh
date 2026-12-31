#!/usr/bin/env bash
SCRIPT_DIRECTORY="/Users/lauri.tervonen/Projects/LogView"
PROJECT_DIRECTORY="/Users/lauri.tervonen/Projects/somethingImportant"

tag_logs() {
  awk -v tag="$1" '{print "[" tag "] " $0; fflush()}'
}

cd "$PROJECT_DIRECTORY" || exit 1
pwd
{
  # start a bunch of services that write their own tag at the beginning of each line
  npm run start:service1 &
  npm run start:service2 &
  npm run start:service3 &
  # pipe logs from a docker container
  docker logs -f --tail 100 container-service 2>&1 &
  # use awk to add a tag if the service doesn't write one automatically
  docker logs -f --tail 100 db-container 2>&1 | tag_logs db-service &
  wait
} 2>&1 | python3 "$SCRIPT_DIRECTORY/logview.py"
