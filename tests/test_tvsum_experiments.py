"""Readonly experiment routing, frozen source and window-image contracts."""
import hashlib
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from merit_qvh.trace_viewer import make_handler
from merit_qvh.tvsum_experiments import LatestExperiment, TVSumExperiments


def test_latest_artifact_read_rejects_missing_binding_and_mutation(tmp_path):
    store=LatestExperiment.__new__(LatestExperiment)
    path=tmp_path/'record.json';path.write_text('{"status":"invalid"}')
    store.hashes={}
    with pytest.raises(ValueError,match='Unbound'):store.load(path)
    store.hashes[str(path)]=hashlib.sha256(path.read_bytes()).hexdigest()
    assert store.load(path)['status']=='invalid'
    path.write_text('{"status":"complete"}')
    with pytest.raises(ValueError,match='hash mismatch'):store.load(path)


def test_window_pixels_only_from_frozen_cache(tmp_path):
    pixels=np.zeros((2,8,8,3),dtype=np.uint8)
    path=tmp_path/'window.npy';np.save(path,pixels)
    entry=dict(path=str(path),file_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),frame_indices=[0,10])
    store=LatestExperiment.__new__(LatestExperiment)
    store.family='scoring50';store.rows={'v':{}};store.cache={'v':[entry]}
    assert store._image('v','w000000_1').startswith(b'\x89PNG')
    for frame in ['../window','f0001','w999999_0','w000000_2']:
        with pytest.raises(KeyError):store._image('v',frame)
    np.save(path,pixels+1)
    with pytest.raises(ValueError,match='cache changed'):store._image('v','w000000_0')


def test_unknown_experiment_is_not_a_filesystem_path(tmp_path):
    with pytest.raises(KeyError):TVSumExperiments(tmp_path).get('../other')


def test_new_routes_keep_old_qv_and_readonly_media(tmp_path):
    media=tmp_path/'video.mp4';media.write_bytes(bytes(range(128)))
    class Store:
        def index(self):return dict(cases=[dict(vid='v')])
        def case(self,vid):
            if vid!='v':raise KeyError(vid)
            return dict(vid=vid)
        def video_file(self,vid):return media
        def image(self,vid,frame):return b'PNG'
        def trace(self,vid,arm,key):return dict(status='invalid',raw_text='unchanged',arm=arm,key=key)
    class Catalog:
        def catalog(self):return dict(default='scoring50',experiments=[])
        def get(self,profile):
            if profile!='scoring50':raise KeyError(profile)
            return Store()
        def ground_truth(self,profile,vid):
            self.get(profile).case(vid)
            return dict(vid=vid,annotators=20,source_labels_modified=False)
    server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(Store(),tvsum_experiments=Catalog()))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    origin=f'http://127.0.0.1:{server.server_port}'
    try:
        for route in ['/api/cases','/api/tvsum/experiments','/api/tvsum/experiments/scoring50/cases','/api/tvsum/experiments/scoring50/cases/v']:
            with urllib.request.urlopen(origin+route) as response:assert response.status==200
        with urllib.request.urlopen(origin+'/api/tvsum/experiments/scoring50/cases/v/traces/revised_27B/w000000') as response:
            assert json.load(response)['status']=='invalid'
        with urllib.request.urlopen(origin+'/api/tvsum/experiments/scoring50/cases/v/ground-truth') as response:
            assert json.load(response)['annotators']==20
        with urllib.request.urlopen(urllib.request.Request(origin+'/api/tvsum/experiments/scoring50/cases/v/video.mp4',headers={'Range':'bytes=10-19'})) as response:
            assert response.status==206 and response.read()==bytes(range(10,20))
        for route,method,code in [('/api/tvsum/experiments/missing/cases','GET',404),('/api/tvsum/experiments','POST',405)]:
            with pytest.raises(urllib.error.HTTPError) as failure:
                urllib.request.urlopen(urllib.request.Request(origin+route,method=method))
            assert failure.value.code==code
    finally:server.shutdown();server.server_close();thread.join()
