"""Tests para app/web/ranker.py — ranking de fuentes por confiabilidad."""

from __future__ import annotations

from app.web.ranker import format_source_rank, rank_source


class TestRankSource:
    """Tests unitarios para rank_source()."""

    def test_gov_domain(self):
        assert rank_source("https://www.whitehouse.gov/briefing") == 1.0

    def test_colombian_gov_domain(self):
        assert rank_source("https://www.dane.gov.co/estadisticas") == 1.0

    def test_edu_domain(self):
        assert rank_source("https://www.stanford.edu/research") == 1.0

    def test_gob_ar(self):
        assert rank_source("https://www.argentina.gob.ar/educacion") == 1.0

    def test_arxiv(self):
        assert rank_source("https://arxiv.org/abs/2301.00001") == 0.9

    def test_doi(self):
        assert rank_source("https://doi.org/10.1234/example") == 0.9

    def test_github(self):
        assert rank_source("https://github.com/user/repo") == 0.8

    def test_stackoverflow(self):
        assert rank_source("https://stackoverflow.com/questions/123") == 0.8

    def test_pypi(self):
        assert rank_source("https://pypi.org/project/requests/") == 0.8

    def test_wikipedia(self):
        assert rank_source("https://en.wikipedia.org/wiki/Python") == 0.7

    def test_medium(self):
        assert rank_source("https://medium.com/@user/article") == 0.6

    def test_hackernews(self):
        assert rank_source("https://news.ycombinator.com/item?id=123") == 0.6

    def test_unknown_domain(self):
        assert rank_source("https://random-blog.example.com/post") == 0.4

    def test_empty_url(self):
        assert rank_source("") == 0.4

    def test_no_scheme(self):
        assert rank_source("not-a-url") == 0.4

    def test_www_prefix_stripped(self):
        assert rank_source("https://www.github.com/user/repo") == 0.8

    def test_subdomain_of_edu(self):
        assert rank_source("https://cs.stanford.edu/research") == 1.0

    def test_subdomain_of_gov(self):
        assert rank_source("https://www.nsa.gov/info") == 1.0


class TestFormatSourceRank:
    """Tests para format_source_rank()."""

    def test_high_trust(self):
        result = format_source_rank("https://arxiv.org/abs/2301", "Paper Title")
        assert "alta" in result
        assert "Paper Title" in result

    def test_medium_trust(self):
        result = format_source_rank("https://en.wikipedia.org/wiki/Python", "Python")
        assert "media" in result

    def test_low_trust(self):
        result = format_source_rank("https://random-site.com/page", "Random")
        assert "baja" in result

    def test_no_title_falls_back_to_url(self):
        result = format_source_rank("https://github.com/user/repo")
        assert "github.com" in result
