"""Precompute the gene-page sequence JSON and store it on S3.

For every active locus with a DNA sequence annotation, writes

    s3://<bucket>/sequence/<dbentity_id>/sequence_details.json
    s3://<bucket>/sequence/<dbentity_id>/neighbor_sequence_details.json

holding the same JSON as the backend's /locus/{id}/sequence_details and
/locus/{id}/neighbor_sequence_details, gzipped, public-read, with a one-day
Cache-Control. Gene pages read these files first and fall back to the backend
when a file is missing, so loci added since the last run still work.

Files are gzipped deterministically and compared with the stored object's MD5
(its ETag), so a rerun only uploads loci whose sequence or neighbouring genes
changed. Run weekly, and after a genome release or sequence update.

Credentials: S3_ACCESS_KEY / S3_SECRET_KEY if set (as on the servers),
otherwise the default AWS credential chain (e.g. AWS_PROFILE).

Usage:
    python scripts/loading/sequence/upload_sequence_details.py                   # all loci
    python scripts/loading/sequence/upload_sequence_details.py --only S000001855 # just these SGDIDs
    python scripts/loading/sequence/upload_sequence_details.py --dry-run         # build + compare, no upload
"""
import argparse
import gzip
import hashlib
import json
import logging
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import boto3
from botocore.exceptions import ClientError
from sqlalchemy import create_engine

from src.models import Base, DBSession, Dnasequenceannotation, Locusdbentity

logging.basicConfig(format='%(asctime)s %(message)s', level=logging.INFO)
log = logging.getLogger('upload_sequence_details')
log.setLevel(logging.INFO)

S3_BUCKET = os.environ.get('EXPRESSION_S3_BUCKET', 'sgd-prod-expression-details')
S3_REGION = 'us-west-2'
S3_PREFIX = 'sequence/'
CACHE_CONTROL = 'public, max-age=86400'
DOCUMENTS = ('sequence_details', 'neighbor_sequence_details')


def s3_client():
    if os.environ.get('S3_ACCESS_KEY') and os.environ.get('S3_SECRET_KEY'):
        return boto3.client('s3', region_name=S3_REGION, aws_access_key_id=os.environ['S3_ACCESS_KEY'],
                            aws_secret_access_key=os.environ['S3_SECRET_KEY'])
    return boto3.client('s3', region_name=S3_REGION)


def get_locus_ids(sgdids):
    query = DBSession.query(Locusdbentity.dbentity_id).filter(
        Locusdbentity.dbentity_status == 'Active',
        Locusdbentity.dbentity_id.in_(DBSession.query(Dnasequenceannotation.dbentity_id)))
    if sgdids:
        query = query.filter(Locusdbentity.sgdid.in_(sgdids))
    return [row[0] for row in query.order_by(Locusdbentity.dbentity_id).all()]


def stored_md5(client, key):
    try:
        return client.head_object(Bucket=S3_BUCKET, Key=key)['ETag'].strip('"')
    except ClientError as e:
        if e.response['Error']['Code'] in ('404', 'NoSuchKey', 'NotFound'):
            return None
        raise


def process_locus(client, locus_id, dry_run):
    """Build and upload both documents for one locus; returns the number of files uploaded."""
    uploaded = 0
    try:
        locus = DBSession.query(Locusdbentity).filter_by(dbentity_id=locus_id).one()
        for name in DOCUMENTS:
            data = getattr(locus, name)()
            if not data:
                continue
            # mtime=0 keeps the gzip bytes (and so the MD5) stable between runs
            body = gzip.compress(json.dumps(data).encode('utf-8'), mtime=0)
            key = '%s%d/%s.json' % (S3_PREFIX, locus_id, name)
            if hashlib.md5(body).hexdigest() == stored_md5(client, key):
                continue
            if not dry_run:
                client.put_object(Bucket=S3_BUCKET, Key=key, Body=body, ContentType='application/json',
                                  ContentEncoding='gzip', CacheControl=CACHE_CONTROL, ACL='public-read')
            uploaded += 1
    finally:
        # each worker thread has its own scoped session; keep it from growing
        DBSession.remove()
    return uploaded


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--only', nargs='+', metavar='SGDID', help='just these loci')
    parser.add_argument('--threads', type=int, default=4)
    parser.add_argument('--dry-run', action='store_true', help='build and compare, but do not upload')
    args = parser.parse_args()

    engine = create_engine(os.environ['NEX2_URI'], pool_recycle=3600, pool_size=args.threads + 2)
    DBSession.configure(bind=engine)
    Base.metadata.bind = engine

    locus_ids = get_locus_ids(args.only)
    DBSession.remove()
    log.info('%d loci to check (bucket %s, prefix %s%s)', len(locus_ids), S3_BUCKET, S3_PREFIX,
             ', dry run' if args.dry_run else '')
    client = s3_client()
    start = time.time()
    counts = {'uploaded': 0, 'failed': 0}
    lock = threading.Lock()

    def task(locus_id):
        try:
            uploaded = process_locus(client, locus_id, args.dry_run)
            with lock:
                counts['uploaded'] += uploaded
        except Exception as e:
            log.error('locus %s: %s', locus_id, e)
            with lock:
                counts['failed'] += 1

    with ThreadPoolExecutor(max_workers=args.threads) as pool:
        for n, _ in enumerate(pool.map(task, locus_ids), 1):
            if n % 500 == 0:
                log.info('%d/%d loci checked, %d files %s, %.0f min', n, len(locus_ids), counts['uploaded'],
                         'would be uploaded' if args.dry_run else 'uploaded', (time.time() - start) / 60)
    log.info('done: %d loci, %d files %s, %d failed, %.0f min', len(locus_ids), counts['uploaded'],
             'would be uploaded' if args.dry_run else 'uploaded', counts['failed'], (time.time() - start) / 60)
    sys.exit(1 if counts['failed'] else 0)


if __name__ == '__main__':
    main()
