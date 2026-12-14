# SPDX-FileCopyrightText: 2019-2026 Valéry Febvre
# SPDX-License-Identifier: GPL-3.0-or-later
# Author: Valéry Febvre <vfebvre@easter-eggs.com>

import datetime
from functools import wraps
from gettext import gettext as _
import logging

import requests

from komikku.consts import USER_AGENT
from komikku.servers import Server
from komikku.utils import get_buffer_mime_type
from komikku.utils import is_number

logger = logging.getLogger(__name__)


def get_catalog(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        server = args[0]
        if not server.catalog:
            r = server.session_get(server.api_catalog_url, headers={'Referer': server.catalog_url})
            if r.status_code != 200:
                return func(*args, **kwargs)

            resp_data = r.json()

            results = []
            for item in resp_data['s']:
                if item[5] == 3:
                    # Web novel
                    continue

                results.append({
                    'name': item[1],
                    'slug': item[2],
                    'cover': item[3],
                    'type': item[5],  # 0: manhwa, 1: manhua, 2: manga
                    'views': item[8],
                    'status': item[10],  # 0: ongoing, 1: complete
                    'update': item[12],
                    'last_chapter': item[15][0] if item[15] else None,
                })

            server.catalog = results
        return func(*args, **kwargs)

    return wrapper


class Mangasorigines(Server):
    id = 'mangasorigines'
    name = 'Mangas Kaï (Mangas Origines)'
    lang = 'fr'
    is_nsfw = True

    base_url = 'https://mangaskai.com'
    logo_url = base_url + '/favicon-32.png'
    catalog_url = base_url + '/catalogue'
    manga_url = base_url + '/manga/{0}/'
    api_url = base_url + '/wp'
    api_catalog_url = api_url + '/oeuvres'
    api_manga_url = api_url + '/serie/{0}'
    api_chapter_url = api_url + '/chapitre/{0}/{1}'

    filters = [
        {
            'key': 'types',
            'type': 'select',
            'name': _('Type'),
            'description': _('Filter by Types'),
            'value_type': 'multiple',
            'options': [
                {'key': '0', 'name': _('Manhwa'), 'default': False},
                {'key': '1', 'name': _('Manhua'), 'default': False},
                {'key': '2', 'name': _('Manga'), 'default': False},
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
                {'key': '0', 'name': _('Ongoing')},
                {'key': '1', 'name': _('Complete')},
            ],
        },
    ]

    catalog = None

    def __init__(self):
        if self.session is None:
            self.session = requests.Session()
            self.session.headers.update({'User-Agent': USER_AGENT})

    def get_manga_data(self, initial_data):
        """
        Returns manga data using API

        Initial data should contain at least manga's slug (provided by search)
        """
        assert 'slug' in initial_data, 'Manga slug is missing in initial data'

        r = self.session_get(
            self.api_manga_url.format(initial_data['slug']),
            headers={'Referer': f'{self.base_url}/'},
        )
        if r.status_code != 200:
            return None

        resp_data = r.json()

        data = initial_data.copy()
        data.update({
            'authors': [],
            'scanlators': [],  # not available
            'genres': [],
            'status': None,
            'synopsis': None,
            'chapters': [],
            'server_id': self.id,
        })

        data['name'] = resp_data['t']
        data['cover'] = self.base_url + resp_data['couv']

        # Details
        if resp_data['statut'] == 'on-going':
            data['status'] = 'ongoing'
        elif resp_data['statut'] == 'end':
            data['status'] = 'complete'

        for key in ('auteurs', 'artistes', 'createurs'):
            for author in resp_data[key]:
                if author not in data['authors']:
                    data['authors'].append(author)

        for genre in resp_data['genres']:
            data['genres'].append(genre['nom'])
        if resp_data['type'] and resp_data['type'].capitalize() not in data['genres']:
            data['genres'].append(resp_data['type'].capitalize())

        data['synopsis'] = resp_data['synopsis']

        # Chapters
        for chapter in reversed(resp_data['chapitres']):
            num = chapter['slug'].split('-')[-1]

            data['chapters'].append({
                'slug': chapter['slug'],
                'title': chapter['nom'],
                'num': num if is_number(num) else None,
                'date': datetime.datetime.fromtimestamp(chapter['date']).date(),
            })

        return data

    def get_manga_chapter_data(self, manga_slug, manga_name, chapter_slug, chapter_url):
        """
        Returns manga chapter data using API

        Currently, only pages are expected.
        """
        r = self.session_get(
            self.api_chapter_url.format(manga_slug, chapter_slug),
            headers={
                'Referer': self.manga_url.format(manga_slug),
            },
        )
        if r.status_code != 200:
            return None

        resp_data = r.json()

        data = {
            'pages': [],
        }
        for page in resp_data['pages']:
            data['pages'].append({
                'slug': None,
                'image': page['u'],
            })

        return data

    def get_manga_chapter_page_image(self, manga_slug, manga_name, chapter_slug, page):
        """
        Returns chapter page scan (image) content
        """
        r = self.session_get(page['image'])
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

    def get_manga_url(self, slug, url):
        """
        Returns manga absolute URL
        """
        return self.manga_url.format(slug)

    def get_latest_updates(self, types, status):
        return self.search(None, types, status, 'latest')

    def get_most_populars(self, types, status):
        return self.search(None, types, status, 'popular')

    @get_catalog
    def search(self, term, types, status, orderby=None):
        if not self.catalog:
            logger.warning('Failed to get catalog')
            return None

        if orderby == 'popular':
            items = sorted(self.catalog, key=lambda i: i['views'], reverse=True)[:100]
        elif orderby == 'latest':
            items = sorted(self.catalog, key=lambda i: i['update'], reverse=True)[:100]
        else:
            items = self.catalog

        results = []
        for item in items:
            if term and term.lower() not in item['name'].lower():
                continue

            if types and str(item['type']) not in types:
                continue

            if status and orderby != 'latest' and status != str(item['status']):
                continue

            results.append({
                'slug': item['slug'],
                'name': item['name'],
                'cover': self.base_url + item['cover'],
                'last_chapter': item['last_chapter'],
            })

        return results
