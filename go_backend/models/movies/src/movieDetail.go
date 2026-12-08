package src

import (
	"context"
	"encoding/json"
	"errors"
	"gorm.io/gorm"
	"strconv"
	"strings"
	"time"

	"gorm.io/datatypes"
)

type MovieDetails struct {
	ID              int            `gorm:"column:id;primaryKey;autoIncrement"`
	Title           string         `gorm:"column:title;type:varchar;not null"`
	Overview        string         `gorm:"column:overview;type:text;not null"`
	ReleaseDate     *time.Time     `gorm:"column:release_date;type:date"`
	Genres          datatypes.JSON `gorm:"column:genres;type:jsonb"`
	Actors          datatypes.JSON `gorm:"column:actors;type:jsonb"`
	Directors       datatypes.JSON `gorm:"column:directors;type:jsonb"`
	SearchVector    string         `gorm:"column:search_vector;type:tsvector"`
	AvgRating       float64        `gorm:"column:avg_rating;default:0"`
	RatingCount     int            `gorm:"column:rating_count;default:0"`
	PopularityScore float64        `gorm:"column:popularity_score;default:0"`
	RatingUpdatedAt *time.Time     `gorm:"column:rating_updated_at"`
}

type MovieInfoStruct struct {
	ID          int      `json:"id"`
	Title       string   `json:"title"`
	Poster      string   `json:"poster"`
	Rating      float64  `json:"rating"` // 前端是 number，通常映射为 float64 更安全
	Year        string   `json:"year"`   // 前端用 string，保留一致
	Director    *string  `json:"director,omitempty"`
	Actors      []string `json:"actors,omitempty"`
	Genres      []string `json:"genres,omitempty"`
	ReleaseDate *string  `json:"releaseDate,omitempty"`
	Reviews     *int     `json:"reviews,omitempty"`
	Description *string  `json:"description,omitempty"`
}

// 指定表名（非常重要）
func (MovieDetails) TableName() string {
	return "moviedetails"
}

// 格式化为movieInfoStruct
func formatMovie(movieID int, rating float64, rateN int, detail MovieDetails, poster string) MovieInfoStruct {
	var directors []string
	err := json.Unmarshal(detail.Directors, &directors)
	if err != nil {
		directors = []string{}
	}
	directorStr := strings.Join(directors, " & ")
	var actors []string
	err = json.Unmarshal(detail.Actors, &actors)
	if err != nil {
		actors = []string{}
	}
	var genres []string
	err = json.Unmarshal(detail.Genres, &genres)
	if err != nil {
		genres = []string{}
	}
	release := detail.ReleaseDate.String()
	info := MovieInfoStruct{
		ID:          movieID,
		Title:       detail.Title,
		Poster:      poster,
		Rating:      rating,
		Year:        strconv.Itoa(detail.ReleaseDate.Year()),
		Director:    &(directorStr),
		Actors:      actors,
		Genres:      genres,
		ReleaseDate: &(release),
		Reviews:     &rateN,
		Description: &detail.Overview,
	}
	return info
}

// 返回一个电影的详细信息
func MovieInfo(movieID uint, tx *gorm.DB, ctx context.Context) (MovieInfoStruct, error) {
	ctx, cancel := context.WithTimeout(ctx, 2*60*time.Second)
	defer cancel()

	// 直接从 moviedetails 读取预计算的 AvgRating 和 RatingCount
	detail := MovieDetails{}
	err := tx.WithContext(ctx).Where("id = ?", movieID).First(&detail).Error
	if err != nil {
		return MovieInfoStruct{}, err
	}
	info := formatMovie(int(movieID), detail.AvgRating, detail.RatingCount, detail, MoviePoster(int(movieID)))
	return info, nil
}

func MovieInfoBatch(movieID []int, tx *gorm.DB, ctx context.Context) ([]MovieInfoStruct, error) {
	ctx, cancel := context.WithTimeout(ctx, 2*60*time.Second)
	defer cancel()

	// 直接从 moviedetails 读取预计算的 AvgRating 和 RatingCount
	var details []MovieDetails
	err := tx.WithContext(ctx).
		Where("id IN ?", movieID).
		Find(&details).Error
	if err != nil {
		return nil, err
	}

	// 构建 movieID -> detail 的映射
	detailMap := make(map[int]MovieDetails, len(details))
	for _, d := range details {
		detailMap[d.ID] = d
	}

	// 按 movieID 顺序构建返回结果
	infos := make([]MovieInfoStruct, 0, len(movieID))
	for _, mid := range movieID {
		d, ok := detailMap[mid]
		if !ok {
			continue
		}
		infos = append(infos, formatMovie(mid, d.AvgRating, d.RatingCount, d, MoviePoster(mid)))
	}
	return infos, nil
}

// 模糊搜索功能，使用 pg_trgm 进行 title/actors/directors 模糊匹配
// 支持前缀匹配、错字容忍、大小写不敏感
// offset: 偏移量（从0开始），用于分页
func FuzzySearch(K int, offset int, query string, tx *gorm.DB, ctx context.Context) ([]int, error) {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()

	query = strings.TrimSpace(query)
	if query == "" {
		return []int{}, nil
	}

	var results []int
	likeQuery := "%" + query + "%"

	// 使用 pg_trgm 进行模糊搜索（搜索 title、actors、directors）
	// ILIKE: 大小写不敏感的子串匹配
	// % : trigram 相似度匹配（错字容忍）
	// similarity(): 返回 0-1 的相似度分数
	sql := `
		SELECT id FROM (
			SELECT DISTINCT ON (id) id, similarity(title, ?) AS sim
			FROM moviedetails
			WHERE
				title ILIKE ? OR title % ?
				OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(actors) a WHERE a::text ILIKE ?)
				OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(directors) d WHERE d::text ILIKE ?)
			ORDER BY id, sim DESC
		) t
		ORDER BY sim DESC
		LIMIT ? OFFSET ?
	`

	err := tx.WithContext(ctx).Raw(sql, query, likeQuery, query, likeQuery, likeQuery, K, offset).Pluck("id", &results).Error

	if err != nil {
		return nil, errors.New("模糊查询失败: " + err.Error())
	}

	return results, nil
}
