# SPDX-FileCopyrightText: 2020-2024 Liliana Prikler
# SPDX-License-Identifier: GPL-3.0-or-later
# Author: Liliana Prikler <liliana.prikler@gmail.com>

import json
import requests
from datetime import datetime
from functools import wraps

from komikku.servers import Server
from komikku.utils import get_buffer_mime_type
from komikku.consts import USER_AGENT


class Nhentai(Server):
    id = 'nhentai'
    name = 'NHentai'
    lang = 'en'
    lang_code = 'english'
    is_nsfw_only = True

    web_url = 'https://nhentai.net'
    base_url = web_url + '/api/v2'
    manga_url = web_url + '/g/{0}'
    galleries_url = base_url + '/galleries'
    gallery_url = base_url + '/galleries/{0}'
    search_url = base_url + '/search'

    # default values so indexing at 0 doesn't break
    image_servers = ['']
    thumb_servers = ['']

    def __init__(self):
        if self.session is None:
            self.session = requests.Session()
            self.session.headers.update({'User-Agent': USER_AGENT})

    def get_image_and_thumb_servers(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            server = args[0]
            if server.image_servers[0] == '' or server.thumb_servers[0] == '':
                r = server.session_get(f'{server.base_url}/cdn')
                if r.status_code != 200:
                    return func(*args, **kwargs)

                try:
                    cdn = json.loads(r.text)
                except (json.JSONDecodeError, ValueError):
                    return func(*args, **kwargs)

                server.image_servers = cdn['image_servers']
                server.thumb_servers = cdn['thumb_servers']

            return func(*args, **kwargs)

        return wrapper

    @get_image_and_thumb_servers
    def get_manga_data(self, initial_data):
        """
        Returns manga data by fetching from the nhentai API.

        Initial data should contain at least manga's slug (provided by search).
        """
        assert 'slug' in initial_data, 'Manga slug is missing in initial data'

        r = self.session_get(self.gallery_url.format(initial_data['slug']))
        if r.status_code != 200:
            return None

        try:
            info = json.loads(r.text)
        except (json.JSONDecodeError, ValueError):
            return None

        data = initial_data.copy()
        data.update({
            'authors': [],
            'scanlators': [],
            'genres': [],
            'status': 'complete',
            'synopsis': None,
            'chapters': [],
            'server_id': self.id,
        })

        # Title
        title = info.get('title', {})
        data['name'] = title.get('pretty') or (title.get(
            'japanese') if self.lang == 'ja' else title.get('english')) or 'Unknown'

        # Scanlator
        if len(info.get('scanlator', '')) > 0:
            data['scanlators'].append(info.get('scanlator', ''))

        for t in info.get('tags', []):
            ty = t.get('type', '')
            name = t.get('name', '')

            match ty:
                case 'group' | 'artist':
                    data['authors'].append(name)
                case 'tag':
                    data['genres'].append(name)

        data['cover'] = f"{self.thumb_servers[0]}/{info.get('cover', {}).get('path', '')}"

        chapter = {
            'slug': str(initial_data['slug']),
            'url': initial_data['url'],
            'title': data['name'],
            'scanlators': data['scanlators']
        }

        # Upload date
        upload = info.get('upload_date', None)
        if upload:
            chapter['date'] = datetime.fromtimestamp(upload).date()

        data['chapters'].append(chapter)

        return data

    def get_manga_chapter_data(self, manga_slug, manga_name, chapter_slug, chapter_url):
        """
        Returns manga chapter data by fetching from the nhentai API.
        """
        r = self.session_get(self.gallery_url.format(manga_slug))
        if r.status_code != 200:
            return None

        try:
            info = json.loads(r.text)
        except (json.JSONDecodeError, ValueError):
            return None

        pages = info.get('pages', [])

        return {
            'pages':
                list(map(lambda page: {
                    'slug': page.get('path'),
                }, pages))
        }

    @get_image_and_thumb_servers
    def get_manga_chapter_page_image(self, manga_slug, manga_name, chapter_slug, page):
        """
        Returns chapter page scan (image) content.
        """
        for server in self.image_servers:
            try:
                r = self.session_get(f"{server}/{page.get('slug')}")
            except ConnectionError:
                pass
        if r.status_code != 200:
            return None

        mime_type = get_buffer_mime_type(r.content)
        if not mime_type.startswith('image'):
            return None

        return {
            'buffer': r.content,
            'mime_type': mime_type,
            'name': page.get('slug').split('/')[-1],
        }

    def get_manga_url(self, slug, url):
        """
        Returns manga absolute URL.
        """
        return self.manga_url.format(slug)

    @get_image_and_thumb_servers
    def _parse_search_results(self, data):
        """Parse search results from API response."""
        results = []
        for item in data.get('result', []):
            # This breaks the html unescape
            # title = item.get('japanese_title' if self.lang ==
            #                  'ja' else 'english_title', 'Unknown')
            title = item.get('english_title', 'Unknown')
            cover = f"{self.thumb_servers[0]}/{item.get('thumbnail')}"
            results.append({
                'slug': str(item.get('id')),
                'url': f"{self.web_url}/g/{item.get('id')}",
                'name': title,
                'cover': cover,
            })
        return results

    def get_most_populars(self):
        """
        Returns most popular mangas.
        """

        params = {
            'query': f'language:{self.lang_code}',
            'sort': 'popular',
        }
        r = self.session_get(self.search_url, params=params)

        if r.status_code == 200:
            try:
                data = json.loads(r.text)
                return self._parse_search_results(data)
            except (json.JSONDecodeError, ValueError):
                return None

        return None

    def get_latest_updates(self):
        """
        Returns latest released mangas.
        """

        params = {
            'query': f'language:{self.lang_code}',
            'sort': 'date',
        }
        r = self.session_get(self.search_url, params=params)

        if r.status_code == 200:
            try:
                data = json.loads(r.text)
                return self._parse_search_results(data)
            except (json.JSONDecodeError, ValueError):
                return None

        return None

    def search(self, term):
        """
        Search for manga using the nhentai API search endpoint.
        Supports keywords, exact phrases, negation, and tag filters.
        """

        params = {
            'query': f'{term} language:{self.lang_code}',
            'sort': 'popular'
        }
        r = self.session_get(self.search_url, params=params)

        if r.status_code == 200:
            try:
                data = json.loads(r.text)
                return self._parse_search_results(data)
            except (json.JSONDecodeError, ValueError):
                return None

        return None


class Nhentai_chinese(Nhentai):
    id = 'nhentai_chinese'
    lang = 'zh_Hans'
    lang_code = 'chinese'


class Nhentai_japanese(Nhentai):
    id = 'nhentai_japanese'
    lang = 'ja'
    lang_code = 'japanese'
