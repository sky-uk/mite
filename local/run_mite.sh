#!/bin/bash
# This script is to run local mite processes with dockerized prometheus and grafana

# Make sure to have prometheus and grafana running 
# the prometheus config -> mite/prometheus/prometheus_config_template.yml
# grafana dashboard -> mite/grafana/provisioning/dashboards/mite_docker.json
docker-compose -f docker_compose_monitoring.yml up -d

# Run mite stack w/o controller
mite runner --controller-socket=tcp://127.0.0.1:14301 --out-socket=tcp://127.0.0.1:14302 &
mite duplicator --in-socket=tcp://0.0.0.0:14302 --out-socket=tcp://0.0.0.0:14303 &
mite stats --in-socket=tcp://127.0.0.1:14303 --out-socket=tcp://127.0.0.1:14305 --stats-processors=mite,mite_http,mite_kafka &
mite exporter --in-socket=tcp://127.0.0.1:14305 --stats-output=prometheus://0.0.0.0:9301 &

# Start a mock web server
# python -m http.server 8000 &

# Controller Command
# mite controller --controller-socket=tcp://0.0.0.0:14301 --out-socket=tcp://127.0.0.1:14302 local.demo:scenario &