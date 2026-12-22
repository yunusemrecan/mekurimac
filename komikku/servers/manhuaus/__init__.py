# SPDX-FileCopyrightText: 2019-2026 Valéry Febvre
# SPDX-License-Identifier: GPL-3.0-or-later
# Author: Valéry Febvre <vfebvre@easter-eggs.com>

import json

from bs4 import BeautifulSoup

from komikku.servers.multi.madara import Madara2
from komikku.servers.utils import convert_date_string
from komikku.utils import is_number
from komikku.webview import CompleteChallenge


class Manhuaus(Madara2):
    id = 'manhuaus'
    name = 'Manhuaus'
    lang = 'en'

    is_nsfw = True
    has_cf = True

    base_url = 'https://manhuaus.club'
    manga_url = base_url + '/manga/{0}/'

    @CompleteChallenge()
    def get_manga_data(self, initial_data):
        """
        Returns manga data by scraping manga HTML page content

        Initial data should contain at least manga's slug (provided by search)
        """
        assert 'slug' in initial_data, 'Manga slug is missing in initial data'

        r = self.session_get(self.manga_url.format(initial_data['slug']))
        if r.status_code != 200:
            return None

        soup = BeautifulSoup(r.text, 'lxml')

        data = initial_data.copy()
        data.update({
            'authors': [],     # not available
            'scanlators': [],  # not available
            'genres': [],
            'status': None,
            'synopsis': None,
            'chapters': [],
            'server_id': self.id,
        })
        if r.history and r.history[-1].status_code == 301:
            # Slug has changed
            data['slug'] = r.url.split('/')[-2]

        data['name'] = soup.select_one('.htitle').text.strip()
        data['cover'] = soup.select_one('.hposter img').get('src')

        # Details
        for element in soup.select('.hchips .chip'):
            genre = element.text.strip()
            if genre not in data['genres']:
                data['genres'].append(genre)

        if element := soup.select_one('.htags .htag--status'):
            status = element.text.strip()
            if status == 'Completed':
                data['status'] = 'complete'
            elif status == 'OnGoing':
                data['status'] = 'ongoing'

        synopsis = []
        for element in soup.select('.syn p'):
            if part := element.text.strip():
                synopsis.append(part)
        if synopsis:
            data['synopsis'] = '\n\n'.join(synopsis)

        # Chapters
        if script_element := soup.select_one('script#mk-chapters-data'):
            if script := script_element.string:
                for chapter in reversed(json.loads(script)['items']):
                    if chapter['st'] != 'free':
                        continue

                    data['chapters'].append({
                        'slug': chapter['url'].split('/')[-2],
                        'title': chapter['name'],
                        'num': chapter['num'] if is_number(chapter['num']) else None,
                        'date': convert_date_string(chapter['ago'], languages=[self.lang], format='%B %d, %Y'),
                    })

        return data

    @CompleteChallenge()
    def search(self, term, nsfw, orderby=None):
        params = {
            's': term or '',
            'post_type': 'wp-manga',
        }

        if orderby == 'populars':
            params['m_orderby'] = 'views'
        elif orderby == 'latest':
            params['m_orderby'] = 'latest'

        r = self.session_get(f'{self.base_url}/', params=params)
        if r.status_code != 200:
            return None

        soup = BeautifulSoup(r.text, 'lxml')

        results = []
        for element in soup.select('.c-tabs-item__content'):
            a_element = element.select_one('.post-title a')
            last_chapter_element = element.select_one('.latest-chap .chapter a')
            if cover_element := element.select_one('.tab-thumb > a > img'):
                cover = cover_element.get('data-src')
            else:
                cover = None

            results.append({
                'slug': a_element.get('href').split('/')[-2],
                'name': a_element.text.strip(),
                'cover': cover,
                'last_chapter': last_chapter_element.text.strip() if last_chapter_element else None,
            })

        return results
