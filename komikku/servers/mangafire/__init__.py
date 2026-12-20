# SPDX-FileCopyrightText: 2019-2026 Valéry Febvre
# SPDX-License-Identifier: GPL-3.0-or-later
# Author: Valéry Febvre <vfebvre@easter-eggs.com>

import datetime
from gettext import gettext as _
import json
import time
from urllib.parse import urlencode

from komikku.consts import DOWNLOAD_MAX_DELAY
from komikku.servers import Server
from komikku.utils import get_buffer_mime_type
from komikku.utils import is_number
from komikku.webview import eval_js

LANGUAGES_CODES = {
    'en': 'en',
    'es': 'es',
    'es_419': 'es-la',
    'fr': 'fr',
    'ja': 'ja',
    'pt': 'pt',
    'pt_BR': 'pt-br',
}
SEARCH_RESULTS_PAGES = 3
SEARCH_RESULTS_PAGE_LIMIT = 30
CHAPTERS_PAGE_LIMIT = 100


def api_get(url, api_url, params=None):
    # API requests are signed and responses encrypted by an obfuscated module
    # Run its own axios instance

    if params:
        api_url += '?' + urlencode(params, doseq=True)
    js_code = """
        (function() {
            (async () => {
                let polyfill = [...document.querySelectorAll('link[rel=modulepreload]')]
                    .map((link) => link.href)
                    .find((url) => /\\/polyfill-[^/]+\\.js$/.test(url));
                if (!polyfill) throw new Error('polyfill script URL not found');
                let m = await import(polyfill);
                let api = m.c.create({ baseURL: '/api/v2', withCredentials: true, headers: { Accept: 'application/json' } });
                api.interceptors.request.use((config) => m.a(config, (c) => api.getUri(c)));
                api.interceptors.response.use((response) => m.r(response));
                let results = await Promise.all(['%s'].map((path) => api.get(path).then(
                    (response) => ({ status: response.status, data: response.data }),
                    (e) => ({ status: e?.response?.status ?? 0, data: e?.response?.data ?? null, error: String(e?.message ?? e) }),
                )));
                window.result = JSON.stringify({results});
                document.title = 'resolved';
            })().catch((e) => {window.result = JSON.stringify({e}); document.title = 'resolved';});
        })();
    """
    try:
        return json.loads(eval_js(js_code % api_url, uri=url, wait_ready=True, wait_resolved=True))
    except Exception:
        return None


def convert_old_slug(slug):
    # Old format: slug.hid
    # New format: id-slug
    if '.' in slug:
        slug, id_ = slug.split('.')
        slug = f'{id_}:{slug}'

    return slug if ':' in slug else None


class Mangafire(Server):
    id = 'mangafire'
    name = 'MangaFire'
    lang = 'en'

    is_nsfw = True

    base_url = 'https://mangafire.to'
    logo_url = base_url + '/images/icons/favicon.ico'

    search_url = base_url + '/browse'
    manga_url = base_url + '/title/{0}'

    api_url = base_url + '/api/v2'
    api_search_url = api_url + '/titles'
    api_manga_url = api_url + '/titles/{0}'  # id
    api_chapters_url = api_url + '/titles/{0}/chapters'  # id
    api_chapter_url = api_url + '/chapters/{0}'

    filters = [
        {
            'key': 'content_ratings',
            'type': 'select',
            'name': _('Content Rating'),
            'description': _('Filter by Content Rating'),
            'value_type': 'multiple',
            'options': [
                {'key': 'safe', 'name': _('Safe'), 'default': True},
                {'key': 'suggestive', 'name': _('Suggestive'), 'default': True},
                {'key': 'erotica', 'name': _('Erotica'), 'default': False},
                {'key': 'pornographic', 'name': _('Pornographic'), 'default': False},
            ]
        },
        {
            'key': 'types',
            'type': 'select',
            'name': _('Types'),
            'description': _('Filter by Types'),
            'value_type': 'multiple',
            'options': [
                {'key': 'manga', 'name': _('Manga'), 'default': False},
                {'key': 'manhwa', 'name': _('Manhwa'), 'default': False},
                {'key': 'manhua', 'name': _('Manhua'), 'default': False},
                {'key': 'other', 'name': _('Other'), 'default': False},
            ]
        },
        {
            'key': 'statuses',
            'type': 'select',
            'name': _('Statuses'),
            'description': _('Filter by Statuses'),
            'value_type': 'multiple',
            'options': [
                {'key': 'releasing', 'name': _('Ongoing'), 'default': False},
                {'key': 'finished', 'name': _('Completed'), 'default': False},
                {'key': 'on_hiatus', 'name': _('Hiatus'), 'default': False},
                {'key': 'discontinued', 'name': _('Canceled'), 'default': False},
            ]
        },
    ]

    long_strip_genres = [
        'manhwa',
    ]

    def __init__(self):
        self.session = None

    def get_manga_data(self, initial_data):
        """
        Returns manga data using API

        Initial data should contain at least manga's slug (provided by search)
        """
        assert 'slug' in initial_data, 'Slug is missing in initial data'

        if ':' not in initial_data['slug']:
            if slug := convert_old_slug(initial_data['slug']):
                initial_data['slug'] = slug
            else:
                # Invalid/obsolete slug
                return None

        id_, slug = initial_data['slug'].split(':')

        url = self.api_manga_url.format(id_)
        result = api_get(self.get_manga_url(initial_data['slug'], None), url)
        if result.get('error') or result['results'][0]['status'] != 200:
            return None

        resp_data = result['results'][0]['data']['data']

        data = initial_data.copy()
        data.update({
            'name': resp_data['title'],
            'authors': [],
            'scanlators': [],  # not available?
            'genres': [],
            'status': None,
            'synopsis': None,
            'chapters': [],
            'server_id': self.id,
            'cover': None,
        })

        if resp_data.get('poster') and resp_data['poster'].get('medium'):
            data['cover'] = resp_data['poster']['medium']

        for author in resp_data.get('authors', []):
            data['authors'].append(author['name'])
        for artist in resp_data.get('artists', []):
            artist = artist['name']
            if artist not in data['authors']:
                data['authors'].append(artist.strip())

        if resp_data['status'] == 'releasing':
            data['status'] = 'ongoing'
        elif resp_data['status'] == 'finished':
            data['status'] = 'complete'
        elif resp_data['status'] == 'on_hiatus':
            data['status'] = 'hiatus'
        elif resp_data['status'] == 'discontinued':
            data['status'] = 'suspended'

        for genre in resp_data.get('genres', []):
            data['genres'].append(genre['name'])
        for demographic in resp_data.get('demographics', []):
            data['genres'].append(demographic['name'])
        for theme in resp_data.get('themes', []):
            data['genres'].append(theme['name'])
        if type_ := resp_data.get('type'):
            data['genres'].append(type_)

        if synopsis := resp_data.get('synopsis_html'):
            synopsis = synopsis.replace('<br>', '')
            synopsis = synopsis.replace('target="_blank"', '')
            synopsis = synopsis.replace('rel="noopener noreferrer"', '')
            data['synopsis'] = synopsis.strip()

        data['chapters'] = self.get_manga_chapters_data(data['slug'])

        return data

    def get_manga_chapter_data(self, manga_slug, manga_name, chapter_slug, chapter_url):
        """
        Returns chapter data using API

        Currently, only pages are expected.
        """
        url = self.api_chapter_url.format(chapter_slug)
        result = api_get(self.get_manga_url(manga_slug, None), url)
        if result.get('error') or result['results'][0]['status'] != 200:
            return None

        resp_data = result['results'][0]['data']

        data = {
            'pages': [],
        }
        for index, page in enumerate(resp_data['data']['pages']['items'], start=1):
            data['pages'].append({
                'slug': None,
                'image': page['url'],
                'index': index,
            })

        return data

    def get_manga_chapters_data(self, slug, page=1, chapters=None):
        if chapters is None:
            chapters = []

        id_, _slug = slug.split(':')

        url = self.api_chapters_url.format(id_)
        params = {
            'language': LANGUAGES_CODES[self.lang],
            'order': 'desc',
            'page': page,
            'limit': CHAPTERS_PAGE_LIMIT,
            'with_total': 1,
        }
        result = api_get(self.get_manga_url(slug, None), url, params)
        if result.get('error') or result['results'][0]['status'] != 200:
            return None

        resp_data = result['results'][0]['data']
        rtime = .25

        for chapter in resp_data['data']:
            title = []
            if num := chapter.get('number'):
                title.append(f'Ch. {num}')
            if name := chapter.get('name'):
                title.append(name)
            type_ = chapter.get('type')

            chapters.append({
                'slug': chapter['id'],
                'title': ' '.join(title),
                'scanlators': [type_] if type_ else None,
                'num': num if is_number(num) else None,
                'date': datetime.datetime.fromtimestamp(chapter['created_at']).date(),
            })

        if resp_data['meta']['has_more']:
            if rtime:
                time.sleep(min(rtime * 4, DOWNLOAD_MAX_DELAY))

            self.get_manga_chapters_data(slug, page=page + 1, chapters=chapters)

        return list(reversed(chapters))

    def get_manga_chapter_page_image(self, manga_slug, manga_name, chapter_slug, page):
        """
        Returns chapter page scan (image) content
        """
        r = self.session_get(
            page['image'],
            headers={
                'Referer': f'{self.base_url}/',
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
            'name': '{0:03d}.{1}'.format(page['index'], mime_type.split('/')[-1]),
        }

    def get_manga_url(self, slug, url):
        """
        Returns manga absolute URL
        """
        slug = slug.replace(':', '-')
        return self.manga_url.format(slug)

    def get_manga_list(self, term=None, content_ratings=None, types=None, statuses=None, orderby=None):
        def get_page(page):
            params = {}
            if term:
                params['keyword'] = term

            if content_ratings:
                params['content_ratings[]'] = content_ratings
            if types:
                params['types[]'] = types
            if statuses:
                params['statuses[]'] = statuses

            if orderby == 'popular':
                params['order[views_30d]'] = 'desc'
            elif orderby == 'latest':
                params['order[chapter_updated_at]'] = 'desc'
            else:
                params['order[relevance]'] = 'desc'

            params.update({
                'languages[]': [LANGUAGES_CODES[self.lang]],
                'page': page,
                'limit': SEARCH_RESULTS_PAGE_LIMIT,
                'with_total': 1,
            })

            result = api_get(self.search_url, self.api_search_url, params)
            if result.get('error') or result['results'][0]['status'] != 200:
                return [], False, None

            more = result['results'][0]['data']['meta']['has_more'] and page < SEARCH_RESULTS_PAGES

            return result['results'][0]['data']['data'], more, .25

        results = []
        delay = None
        more = True
        page = 1
        while more:
            if delay:
                time.sleep(delay)

            items, more, rtime = get_page(page)
            for item in items:
                results.append({
                    'slug': f'{item["id"]}:{item["slug"]}',  # noqa
                    'name': item['title'],
                    'cover': item['poster']['medium'],
                    'last_chapter': item.get('latest_chapter'),
                })

            delay = min(rtime * 4, DOWNLOAD_MAX_DELAY) if rtime else None
            page += 1

        return results

    def get_latest_updates(self, content_ratings=None, types=None, statuses=None):
        return self.get_manga_list(
            content_ratings=content_ratings, types=types, statuses=statuses, orderby='latest'
        )

    def get_most_populars(self, content_ratings=None, types=None, statuses=None):
        return self.get_manga_list(
            content_ratings=content_ratings, types=types, statuses=statuses, orderby='popular'
        )

    def search(self, term, content_ratings=None, types=None, statuses=None):
        return self.get_manga_list(
            term=term, content_ratings=content_ratings, types=types, statuses=statuses
        )


class Mangafire_es(Mangafire):
    id = 'mangafire_es'
    name = 'MangaFire'
    lang = 'es'


class Mangafire_es_419(Mangafire):
    id = 'mangafire_es_419'
    name = 'MangaFire'
    lang = 'es_419'


class Mangafire_fr(Mangafire):
    id = 'mangafire_fr'
    name = 'MangaFire'
    lang = 'fr'


class Mangafire_ja(Mangafire):
    id = 'mangafire_ja'
    name = 'MangaFire'
    lang = 'ja'


class Mangafire_pt(Mangafire):
    id = 'mangafire_pt'
    name = 'MangaFire'
    lang = 'pt'


class Mangafire_pt_br(Mangafire):
    id = 'mangafire_pt_br'
    name = 'MangaFire'
    lang = 'pt_BR'
