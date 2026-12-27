# SPDX-FileCopyrightText: 2019-2026 Valéry Febvre
# SPDX-License-Identifier: GPL-3.0-or-later
# Author: Valéry Febvre <vfebvre@easter-eggs.com>

from gettext import gettext as _
import logging

import requests

from komikku.consts import USER_AGENT
from komikku.servers import Server
from komikku.servers.utils import convert_date_string
from komikku.utils import get_buffer_mime_type
from komikku.utils import is_number

logger = logging.getLogger(__name__)


class Rawkuma(Server):
    id = 'rawkuma'
    name = 'Rawkuma'
    lang = 'ja'

    is_nsfw = True

    base_url = 'https://rawkuma.net'
    logo_url = base_url + '/favicon.ico'

    api_base_url = base_url + '/api/v1'
    api_manga_list_url = api_base_url + '/series'
    api_manga_url = api_base_url + '/series/{0}'
    api_chapters_url = api_base_url + '/series/{0}/chapters'
    api_chapter_url = api_base_url + '/series/{0}/chapters/{1}'

    manga_url = base_url + '/series/{0}'
    chapter_url = base_url + '/series/{0}/chapter/{1}'

    filters = [
        {
            'key': 'type_',
            'type': 'select',
            'name': _('Type'),
            'description': _('Filter by Type'),
            'value_type': 'single',
            'default': '',
            'options': [
                {'key': '', 'name': _('All')},
                {'key': 'manga', 'name': _('Manga')},
                {'key': 'manhwa', 'name': _('Manhwa')},
                {'key': 'manhua', 'name': _('Manhua')},
            ],
        },
        {
            'key': 'status',
            'type': 'select',
            'name': _('Status'),
            'description': _('Filter by Status'),
            'value_type': 'single',
            'default': '',
            'options': [
                {'key': '', 'name': _('All')},
                {'key': 'ongoing', 'name': _('Ongoing')},
                {'key': 'completed', 'name': _('Completed')},
                {'key': 'hiatus', 'name': _('Hiatus')},
            ],
        },
    ]

    def __init__(self):
        if self.session is None:
            self.session = requests.Session()
            self.session.headers.update({'User-Agent': USER_AGENT})

    def get_manga_data(self, initial_data):
        """
        Returns manga data by scraping manga HTML page content

        Initial data should contain at least manga's slug (provided by search)
        """
        assert 'slug' in initial_data, 'Manga slug is missing in initial data'

        r = self.session_get(
            self.api_manga_url.format(initial_data['slug']),
            headers={
                'Referer': self.manga_url.format(initial_data['slug'])
            }
        )
        if r.status_code != 200:
            return None

        resp_data = r.json()
        if resp_data['status'] != 'OK':
            return None

        resp_data = resp_data['data']

        data = initial_data.copy()
        data.update({
            'authors': [],
            'scanlators': [],
            'genres': [],
            'status': None,
            'synopsis': None,
            'chapters': [],
            'server_id': self.id,
        })

        data['name'] = resp_data['title']
        data['cover'] = resp_data['coverUrl']

        if status := resp_data['status']:
            if status == 'ongoing':
                data['status'] = 'ongoing'
            elif status == 'completed':
                data['status'] = 'complete'
            elif status == 'hiatus':
                data['status'] = 'hiatus'

        for genre in resp_data.get('genres', []):
            data['genres'].append(genre['name'])
        if type_ := resp_data.get('type'):
            data['genres'].append(type_.capitalize())

        for author in resp_data.get('authors', []):
            data['authors'].append(author['name'])
        for author in resp_data.get('artists', []):
            if author['name'] not in data['authors']:
                data['authors'].append(author['name'])

        if scanlator := resp_data.get('serialization'):
            data['scanlators'].append(scanlator)

        if synopsis := resp_data.get('synopsis'):
            data['synopsis'] = synopsis.replace('<hr>', '').strip()

        # Chapters
        r = self.session_get(
            self.api_chapters_url.format(data['slug']),
            params={
                'view': 'index',
            },
            headers={
                'Referer': self.manga_url.format(initial_data['slug']),
            }
        )
        if r.status_code != 200:
            return None

        resp_data = r.json()
        if resp_data['status'] != 'OK':
            return None

        for chapter in reversed(resp_data['data']):
            num = chapter['number']
            date = chapter.get('publishedAt')

            data['chapters'].append({
                'slug': num,
                'title': f'Chapter {num}',
                'num': num if is_number(num) else None,
                'date': convert_date_string(date.split('T')[0], format='%Y-%m-%d') if date else None,
            })

        return data

    def get_manga_chapter_data(self, manga_slug, manga_name, chapter_slug, chapter_url):
        """
        Returns manga chapter data by scraping chapter HTML page content

        Currently, only pages are expected.
        """
        r = self.session_get(
            self.api_chapter_url.format(manga_slug, chapter_slug),
            headers={
                'Referer': self.manga_url.format(manga_slug),
            })
        if r.status_code != 200:
            return None

        resp_data = r.json()
        if resp_data['status'] != 'OK':
            return None

        resp_data = resp_data['data']

        data = {
            'pages': [],
        }
        for image in resp_data['images']:
            data['pages'].append({
                'slug': None,
                'image': image['url'],
            })

        return data

    def get_manga_chapter_page_image(self, manga_slug, manga_name, chapter_slug, page):
        """
        Returns chapter page scan (image) content
        """
        r = self.session_get(
            page['image'],
            headers={
                'Referer': self.chapter_url.format(manga_slug, chapter_slug),
            }
        )
        if r.status_code != 200:
            return None

        mime_type = get_buffer_mime_type(r.content)
        if not mime_type.startswith('image'):
            return None

        return {
            'buffer': r.content,
            'mime_type': mime_type,
            'name': page['image'].split('/')[-1],
        }

    def get_manga_list(self, term=None, status=None, type_=None, orderby=None):
        params = {}
        if term:
            params['q'] = term

        if status:
            params['status'] = status

        if type_:
            params['type'] = type_

        if orderby:
            params['sort'] = 'updated' if orderby == 'latest' else 'views'
            params['order'] = 'desc'
            params['page'] = 1

        params['limit'] = 50

        r = self.session_get(
            self.api_manga_list_url,
            params=params,
            headers={
                'Referer': f'{self.base_url}/',
            }
        )
        if r.status_code != 200:
            return None

        resp_data = r.json()
        if resp_data['status'] != 'OK':
            return None

        results = []
        for item in resp_data['data']:
            results.append({
                'slug': item['slug'],
                'name': item['title'],
                'cover': item['coverUrl'],
                'last_chapter': item['latestChapters'][0]['number'] if item.get('latestChapters') else None,
            })

        return results

    def get_manga_url(self, slug, url):
        """
        Returns manga absolute URL
        """
        return self.manga_url.format(slug)

    def get_latest_updates(self, status=None, type_=None):
        return self.get_manga_list(status=status, type_=type_, orderby='latest')

    def get_most_populars(self, status=None, type_=None):
        return self.get_manga_list(status=status, type_=type_, orderby='popular')

    def search(self, term, status=None, type_=None):
        return self.get_manga_list(term=term, status=status, type_=type_)
