"""Exercise AND/OR candidate filtering without model or database calls."""
from datetime import date
from types import SimpleNamespace
import unittest

import agent  # Sets up the project's existing flat import paths.
from agent.subagent.recommandAgent import (
    CandidateMovie,
    DataFilter,
    GenreFilter,
    Genres,
    MovieFilter,
    MovieFilters,
    RecommendAgentBuilder,
)


class RecommendFiltersTest(unittest.TestCase):
    def setUp(self):
        self.movies = {}
        groups = (
            (Genres.SciFi, 2005),
            (Genres.Comedy, 2020),
            (Genres.SciFi, 2020),
            (Genres.Documentary, 1995),
        )
        for group_index, (genre, year) in enumerate(groups):
            for offset in range(1, 6):
                movie_id = group_index * 5 + offset
                self.movies[movie_id] = CandidateMovie(
                    movie_id=movie_id,
                    sources={"rag"},
                    raw_scores={"rag": 0.5},
                    merge_score=0.25,
                    filter_score=0.0,
                    rerank_score=0.0,
                    prediction_score=4.0,
                    popularity_score=1.0,
                    movieDetails=SimpleNamespace(
                        genres=[genre.value],
                        release_date=date(year, 1, 1),
                    ),
                )
        builder = RecommendAgentBuilder.__new__(RecommendAgentBuilder)
        builder.conditionRecallMoviesLen = 5
        self.filter_node = builder._filterBuilder()

    def group(self, genre, action=None, year=None):
        return MovieFilter(
            genreFilter=[GenreFilter(action="Include", genres=[genre])],
            dataFilter=(
                [DataFilter(action=action, data=[date(year, 1, 1)])]
                if action is not None else []
            ),
        )

    def run_filter(self, *groups):
        return self.filter_node(SimpleNamespace(
            movies=self.movies,
            filter=MovieFilters(filters=list(groups)),
        ))

    def test_and_keeps_only_movies_matching_both_conditions(self):
        result = self.run_filter(self.group(Genres.SciFi, "Greater", 2010))

        self.assertEqual(set(result["filteredMovies"]), set(range(11, 16)))
        self.assertTrue(all(
            movie.filter_score == 16
            for movie in result["filteredMovies"].values()
        ))
        self.assertEqual(result["unsuccessful_filter"].filters, [])
        self.assertEqual(set(self.movies), set(range(1, 21)))

    def test_or_unions_independently_filtered_groups(self):
        result = self.run_filter(
            self.group(Genres.SciFi, "Greater", 2010),
            self.group(Genres.Documentary, "Less", 2000),
        )

        self.assertEqual(set(result["filteredMovies"]), set(range(11, 21)))
        self.assertTrue(all(
            movie.filter_score == 16
            for movie in result["filteredMovies"].values()
        ))
        self.assertEqual(result["unsuccessful_filter"].filters, [])

    def test_overlapping_or_groups_accumulate_scores_without_duplicates(self):
        result = self.run_filter(
            self.group(Genres.SciFi, "Greater", 2010),
            self.group(Genres.SciFi),
        )

        self.assertEqual(
            set(result["filteredMovies"]),
            set(range(1, 6)) | set(range(11, 16)),
        )
        for movie_id in range(1, 6):
            self.assertEqual(result["filteredMovies"][movie_id].filter_score, 4)
        for movie_id in range(11, 16):
            self.assertEqual(result["filteredMovies"][movie_id].filter_score, 20)

    def test_disjoint_conditions_mark_group_for_recall(self):
        group = self.group(Genres.SciFi, "Less", 2000)
        result = self.run_filter(group)

        self.assertEqual(result["filteredMovies"], {})
        self.assertEqual(result["unsuccessful_filter"].filters, [group])

    def test_intersection_below_threshold_preserves_recall_behavior(self):
        del self.movies[15]  # Each condition still matches nine; intersection is four.
        group = self.group(Genres.SciFi, "Greater", 2010)
        result = self.run_filter(
            group,
            self.group(Genres.Documentary, "Less", 2000),
        )

        self.assertEqual(set(result["filteredMovies"]), set(range(16, 21)))
        self.assertEqual(result["unsuccessful_filter"].filters, [group])

    def test_missing_or_empty_filters_preserve_candidates(self):
        for filters in (None, MovieFilters(filters=[])):
            with self.subTest(filters=filters):
                result = self.filter_node(SimpleNamespace(
                    movies=self.movies,
                    filter=filters,
                ))
                self.assertEqual(set(result["filteredMovies"]), set(range(1, 21)))
                self.assertTrue(all(
                    movie.filter_score == 0
                    for movie in result["filteredMovies"].values()
                ))


if __name__ == "__main__":
    unittest.main()
