import json
import os
import socket
import sys

if sys.argv[1] == "secret":
    keys = "PGHOST PGDATABASE PGUSER PGPASSWORD REDIS_URL MINIO_ROOT_PASSWORD USER_RPM TENANT_RPM"
    print(json.dumps(dict(apiVersion="v1", kind="Secret", metadata=dict(name="api-env"),
                          stringData={k:os.environ[k] for k in keys.split()})))
else:
    print(json.dumps({host:socket.gethostbyname(host) for host in
                      "db storage cache embed chat keycloak multilingual writer".split()}))
