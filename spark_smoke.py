"""Minimal Python worker and hostname probe, submitted only to the authorized cluster."""
import json
import socket
import sys
from pyspark import SparkConf, SparkContext


def info(_):
    return (socket.gethostname(), list(sys.version_info[:3]))


if __name__ == '__main__':
    sc = SparkContext(conf=SparkConf().setAppName('CookbookPythonPreflight'))
    try:
        driver, workers = info(None), sc.parallelize(range(4), 4).map(info).collect()
        print('COOKBOOK_PREFLIGHT ' + json.dumps({'driver': driver, 'workers': workers}))
        if any(version[:2] != driver[1][:2] for _, version in workers):
            raise RuntimeError('Python major/minor version differs across driver and worker')
    finally:
        sc.stop()
