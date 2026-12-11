#! /bin/sh
# Weekly refresh of the gene-page sequence JSON on S3 (sequence/<locus id>/...
# in the expression details bucket), read by the gene page Sequence section
# before it falls back to the backend. Only changed files are uploaded, so a
# normal week takes about an hour and uploads little.
# crontab on sgd-curate (Sundays 12:00 UTC):
#   0 12 * * 0 /bin/bash /data/www/SGDBackend-Nex2/system_config/cron/upload_sequence_details.sh

cd /data/www/SGDBackend-Nex2
source venv/bin/activate && source prod_variables.sh && PYTHONPATH=. python scripts/loading/sequence/upload_sequence_details.py &>> /data/www/logs/sequence_details_upload.log
