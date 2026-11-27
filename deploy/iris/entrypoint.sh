#!/bin/sh
# Railway mounts the volume at /durable owned by root (with a lost+found). IRIS runs as
# irisowner and wants its durable data directory ($ISC_DATA_DIRECTORY=/durable/iris) to be
# new or empty on first start. Give irisowner the mount, then drop privileges and start the
# stock entrypoint.
set -e
if [ "$(id -u)" = "0" ]; then
  mount_dir=$(dirname "$ISC_DATA_DIRECTORY")
  chown irisowner:irisowner "$mount_dir"
  if [ -d "$ISC_DATA_DIRECTORY" ] && [ "$(stat -c %U "$ISC_DATA_DIRECTORY")" != "irisowner" ]; then
    chown -R irisowner:irisowner "$ISC_DATA_DIRECTORY"
  fi
  export HOME=/home/irisowner USER=irisowner
  exec setpriv --reuid=irisowner --regid=irisowner --init-groups /tini -- /iris-main "$@"
fi
exec /tini -- /iris-main "$@"
