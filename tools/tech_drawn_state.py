"""Tech, Drawn publication and immutable authoring state on the history branch."""
import base64
from datetime import date
import json
import re

from tools.tech_history_state import HistoryLedger


class TechDrawnLedger(HistoryLedger):
    @staticmethod
    def _path(day):
        return '/contents/tech-drawn/' + date.fromisoformat(day).isoformat() + '.json'


class TechDrawnState(HistoryLedger):
    def read_path(self, path):
        response=self._request('GET',path,allowed=(200,404),params={'ref':self.branch})
        if response.status_code==404: return None,None
        data=response.json()
        return json.loads(base64.b64decode(data['content'])),data['sha']

    def write_path(self, path, value, sha=None):
        self._ensure_branch()
        payload={'message':'Retain Tech, Drawn editorial state','branch':self.branch,
                 'content':base64.b64encode(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).decode()}
        if sha: payload['sha']=sha
        response=self._request('PUT',path,allowed=(200,201),json=payload)
        return response.json()['content']['sha']

    @staticmethod
    def episode_path(day):
        return '/contents/tech-drawn-episodes/' + date.fromisoformat(day).isoformat() + '.json'

    @staticmethod
    def topic_path(topic_id):
        if not re.fullmatch(r'[a-z0-9_]{1,64}',str(topic_id)):
            raise ValueError('Invalid topic identity')
        return '/contents/tech-drawn-topics/' + topic_id + '.json'

    @staticmethod
    def preview_path(run_id):
        if not str(run_id).isdigit(): raise ValueError('Invalid preview run ID')
        return '/contents/tech-drawn-previews/' + str(run_id) + '.json'

    def retain_episode(self, day, episode):
        path=self.episode_path(day)
        prior, _ = self.read_path(path)
        if prior is not None:
            if prior != episode: raise ValueError('Cannot replace a retained gated episode')
            return prior
        self.write_path(path,episode)
        return episode

    def mark_used(self, topic_id, day):
        path=self.topic_path(topic_id)
        current,sha=self.read_path(path)
        if current and current.get('status')=='used':
            if current.get('used_date')!=day: raise ValueError('Topic was already published on a different day')
            return
        self.write_path(path,{'id':topic_id,'status':'used','used_date':date.fromisoformat(day).isoformat()},sha)

    def reserve_topic(self, topic_id, day):
        path=self.topic_path(topic_id)
        current,sha=self.read_path(path)
        if current:
            if current.get('status')=='reserved' and current.get('date')==day: return
            raise ValueError('Topic already reserved, used, or awaiting asset repair')
        self.write_path(path,{'id':topic_id,'status':'reserved','date':date.fromisoformat(day).isoformat()},sha)

    def mark_needs_asset(self, topic_id, reason):
        path=self.topic_path(topic_id)
        current,sha=self.read_path(path)
        if current and current.get('status')=='used': return
        self.write_path(path,{'id':topic_id,'status':'needs_asset','reason':str(reason)[:300]},sha)
