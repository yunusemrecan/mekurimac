# SPDX-FileCopyrightText: 2019-2025 Valéry Febvre
# SPDX-License-Identifier: GPL-3.0-or-later
# Author: Valéry Febvre <vfebvre@easter-eggs.com>

from komikku.servers.multi.madara import Madara


class Mangascantrad(Madara):
    id = 'mangascantrad'
    name = 'Manga-Scantrad'
    lang = 'fr'
    is_nsfw = True

    date_format = None

    base_url = 'https://manga-scantrad.com'
    logo_url = base_url + '/wp-content/uploads/2020/03/manga-scantrad-logo-2-150x150.png'
    chapters_url = base_url + '/manga/{0}/ajax/chapters/'

    images_src_attr = 'data-mst-reader-src'
