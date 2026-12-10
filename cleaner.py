"""
    Remove unwanted files from the web root or S3 by argument:
        - web root: Local certificate folders generated before uploading to S3
        - AWS/S3:   .PNG files of Learner Certificate

    Usage:
        (certs) certs@learning-tribes:~$ pwd
        /edx/app/certs
        $ sudo -H -u certs bash
        (certs) certs@learning-tribes:~$ source /edx/app/certs/venvs/certs/bin/activate
        (certs) certs@learning-tribes:~$ /edx/app/certs/venvs/certs/bin/python /edx/app/certs/certificates/cleaner.py --target_type=[s3|dfs] --start_date=[date of dfs] [--dryrun]
        [INFO] Dryrun Mode=True | cleaning AWS/S3 files, Bucket Name=lt-learning-customer2-default
        Done !

    `--target_type=dfs` is kept as the flag name for compatibility with existing invocations,
    but it now cleans `settings.CERT_WEB_ROOT`, which is where the renderer publishes. The two
    paths it used to hard-code (`/edx/var/certs/www-data/...`) predate the move to
    `/edx/app/certs/www-data` and would have cleaned nothing.
"""
from argparse import ArgumentParser, ArgumentTypeError
from datetime import datetime
import os
import shutil
from sys import exit as process_terminate
from traceback import format_exc
import uuid

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

import settings


def _s3_client():
    """boto3 S3 client, honouring CERT_AWS_ENDPOINT so this works against a local endpoint too.

    Mirrors `gen_cert._s3_client()`: the same settings, the same `request_checksum_calculation`
    setting so a LocalStack endpoint accepts the requests, and the same default of None for the
    endpoint so production still reaches real AWS.
    """
    return boto3.client(
        's3',
        aws_access_key_id=settings.CERT_AWS_ID or None,
        aws_secret_access_key=settings.CERT_AWS_KEY or None,
        region_name=getattr(settings, 'CERT_AWS_REGION', None) or 'us-east-1',
        endpoint_url=getattr(settings, 'CERT_AWS_ENDPOINT', None) or None,
        config=Config(signature_version='s3v4', request_checksum_calculation='when_required'),
    )


class DFSCleaner(object):
    """Clean unwanted files in the web root (folders: downloads + cert).

    And we can specify the `End Date` of date range in the process.
    """
    # `settings.CERT_WEB_ROOT` is where the renderer publishes; the literal paths this class used
    # to carry pointed at `/edx/var/certs/www-data`, which no deployment in this tree uses.
    TARGET_SUBFOLDERS = ['downloads', 'cert']

    def target_folders(self):
        return [os.path.join(settings.CERT_WEB_ROOT, name) for name in self.TARGET_SUBFOLDERS]

    def run(self, dryrun, start_date):
        target_folders = self.target_folders()
        print('[INFO] cleaning "DFS" files since {} in folders : {}'.format(
            start_date, ' + '.join(target_folders)))

        for root_folder in target_folders:
            if not os.path.isdir(root_folder):
                print('[INFO] {} does not exist, skipping'.format(root_folder))
                continue

            if dryrun:
                print('[INFO] ################# Root folder {} #################'.format(root_folder))

            for folder_name in os.listdir(root_folder):
                resource_folder = os.path.join(root_folder, folder_name)
                if os.path.isdir(resource_folder):
                    mod_time = datetime.fromtimestamp(os.path.getmtime(resource_folder))
                    if mod_time >= start_date:
                        if dryrun:
                            print("[INFO] DELETING {} (Modified: {})".format(resource_folder, mod_time))
                        else:
                            shutil.rmtree(resource_folder)  # Delete folder and its contents


class S3LearnerCertPNGCleaner(object):
    """Delete PNG files associated with `Learner certificates` on S3.

    Ported from boto2, which is no longer installed: the requirements carry boto3 only, so the
    module could not even be imported. The boto2 pagination (`bucket.list(prefix=, marker=)`) maps
    to `list_objects_v2`, whose continuation token is the boto2 marker's replacement.
    """
    BUCKET = settings.CERT_BUCKET
    CERT_FILE_PREFIX = 'downloads/'
    CERT_FILE_SUFFIX = '.png'
    FILE_USERNAME_SEPARATOR = '_course-v1'

    def __init__(self):
        print("[INFO] cleaning 'AWS/S3' learner certificates '.PNG' files in Bucket[{}]".format(self.BUCKET))
        self.s3 = _s3_client()
        # boto2's get_bucket() validated existence and credentials up front; head_bucket keeps that
        # fail-fast behaviour instead of discovering the problem on the first listing.
        self.s3.head_bucket(Bucket=self.BUCKET)

    @classmethod
    def is_leaner_certificate(cls, s3_uri):
        """Return `True`: Learner Certificate
            `False`: Example Certificate
            `None`: Unrecognized
        """
        sectors = s3_uri.split(cls.FILE_USERNAME_SEPARATOR)
        if len(sectors) < 2:
            raise ValueError

        _username_or_uuid = sectors[0].split('/')[-1]
        if _username_or_uuid:
            try:
                uuid.UUID(_username_or_uuid)
                return False        # (UUID): Example Certificate
            except ValueError:
                return True         # (Username): It's a Learner Certificate if ValueError raised here.

        raise ValueError

    def run(self, dryrun):
        example_cert_number = 0
        unrecognized_number = 0
        removed_learner_png_number = 0
        continuation_token = None

        while True:
            kwargs = {'Bucket': self.BUCKET, 'Prefix': self.CERT_FILE_PREFIX}
            if continuation_token:
                kwargs['ContinuationToken'] = continuation_token
            page = self.s3.list_objects_v2(**kwargs)

            for entry in page.get('Contents', []):
                png_resource_uri = entry['Key']
                if not png_resource_uri.endswith(self.CERT_FILE_SUFFIX):
                    continue

                try:
                    if self.is_leaner_certificate(png_resource_uri):
                        if dryrun:
                            print("[INFO] DELETING Learner Certificate PNG: {} ".format(png_resource_uri))
                        else:
                            self.s3.delete_object(Bucket=self.BUCKET, Key=png_resource_uri)
                            removed_learner_png_number += 1
                    else:
                        example_cert_number += 1
                except ValueError:
                    print("[ERROR] Got an Unrecognized URI : {}".format(png_resource_uri))
                    unrecognized_number += 1

            if not page.get('IsTruncated'):
                break
            continuation_token = page.get('NextContinuationToken')

        print(
            "[INFO] Example Certificate Number = {}, Unrecognized URI Number = {}, Removed Learner Certificate PNG Number = {}".format(
                example_cert_number, unrecognized_number, removed_learner_png_number
            )
        )


if __name__ == "__main__":
    try:
        def argStr2Date(arg_str):
            try:
                return datetime.strptime(arg_str, "%Y-%m-%d")
            except ValueError:
                raise ArgumentTypeError("Invalid datetime format: '{}'. Expected Format: 2019-12-06".format(arg_str))

        parser = ArgumentParser(description="A resource ( web root / S3 ) cleaner.")
        parser.add_argument("--target_type", default="EmptyType", help="Options => dfs / s3")
        parser.add_argument("--dryrun", action="store_true", help="to log file names instead of deleting files")
        parser.add_argument("--start_date", type=argStr2Date, default=None, help="Start time in format: '2019-12-06'")

        args = parser.parse_args()
        print("[INFO] Dryrun mode : {}".format("ON" if args.dryrun else "OFF"))

        ########### Start to run cleaning task ###########
        if args.target_type == "dfs":
            if not args.start_date:
                raise Exception("Invalid start date input. [Option] --start_date")

            DFSCleaner().run(args.dryrun, args.start_date)

        elif args.target_type == "s3":
            S3LearnerCertPNGCleaner().run(args.dryrun)

        else:
            raise Exception("[Error] Invalid target type: {}".format(args.target_type))

        print("Done !")

    except Exception:
        print("[Exception]: {err_msg}".format(err_msg=format_exc()))
        process_terminate(10)
