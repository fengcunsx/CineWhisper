package movies

import (
	"bufio"
	"encoding/csv"
	"fmt"
	"io"
	"log"
	"movieAGI/go_backend/models/movies/src"
	"os"
	"strconv"
	"strings"
	"time"

	"gorm.io/driver/postgres"
	"gorm.io/gorm"
	"gorm.io/gorm/clause"
)

// File paths - loaded from config at runtime
var (
	movie_file     string
	rating_file    string
	tag_file       string
	gTag_file      string
	gTagScore_file string
)

func InitData() error {
	err := DropAllTables()
	if err != nil {
		fmt.Println(err)
		return err
	}
	//var err error
	err = MigrateTables()
	if err != nil {
		fmt.Println(err)
		return err
	}
	err = ImportMovie(movie_file, DefaultDB)
	if err != nil {
		return err
	}
	log.Println("success import movie.csv")
	err = ImportRatings(rating_file, DefaultDB)
	if err != nil {
		return err
	}
	log.Println("success import ratings.csv")
	err = ImportTags(tag_file, DefaultDB)
	if err != nil {
		return err
	}
	log.Println("success import tags.csv")
	err = ImportGTags(gTag_file, DefaultDB)
	if err != nil {
		return err
	}
	log.Println("success import gTags.csv")
	err = ImportGTagScore(gTagScore_file, DefaultDB)
	if err != nil {
		return err
	}
	log.Println("success import gTagScore.csv")
	return nil
}

func DropAllTables() error {
	// 获取当前数据库中的所有表名
	db := DefaultDB.Begin()
	tables, err := db.Migrator().GetTables()
	if err != nil {
		db.Rollback()
		return err
	}

	// 禁用外键约束（PostgreSQL使用禁用触发器的方式）
	if err := db.Exec("SET session_replication_role = replica;").Error; err != nil {
		db.Rollback()
		return fmt.Errorf("禁用外键约束失败: %v", err)
	}

	// 删除所有表
	for _, table := range tables {
		if err := db.Migrator().DropTable(table); err != nil {
			db.Rollback()
			return fmt.Errorf("删除表 %s 失败: %v", table, err)
		}
		fmt.Printf("已删除表: %s\n", table)
	}

	// 重新启用外键约束
	if err := db.Exec("SET session_replication_role = DEFAULT;").Error; err != nil {
		return fmt.Errorf("启用外键约束失败: %v", err)
	}
	db.Commit()
	return nil
}

var DefaultDB *gorm.DB

// InitFilePaths sets up file paths from config
func InitFilePaths(dataPath string) {
	movie_file = dataPath + "movie.csv"
	rating_file = dataPath + "rating.csv"
	tag_file = dataPath + "tag.csv"
	gTag_file = dataPath + "genome_tags.csv"
	gTagScore_file = dataPath + "genome_scores.csv"
}

func ConnectDB(dsn string) (err error) {
	DefaultDB, err = gorm.Open(postgres.Open(dsn), &gorm.Config{})
	if err != nil {
		log.Println("Error connecting to database")
		return err
	}
	// 配置连接池
	sqlDB, err := DefaultDB.DB()
	if err != nil {
		return err
	}
	sqlDB.SetMaxOpenConns(25)
	sqlDB.SetMaxIdleConns(10)
	sqlDB.SetConnMaxLifetime(5 * time.Minute)
	return nil
}

func MigrateTables() (err error) {

	err = DefaultDB.AutoMigrate(
		&src.User{},
		&src.Movie{},
		&src.Tag{},
		&src.Rating{},
		&src.GTag{},
		&src.GTagScore{},
		&src.Genre{},
		&src.GenreMovie{},
		&src.Recommendation{},
		&src.MovieDetails{},
		&src.Top{},
		&src.Preference{},
		&src.Comment{},
	)
	if err != nil {
		log.Println("Error migrating tables")
	}
	// 创建额外索引（GORM AutoMigrate 无法处理的索引）
	if err = createExtraIndexes(); err != nil {
		log.Printf("Warning: createExtraIndexes failed: %v", err)
	}
	return nil
}

// createExtraIndexes 创建 GORM AutoMigrate 无法处理的额外索引
func createExtraIndexes() error {
	// GIN 索引加速全文搜索
	if err := DefaultDB.Exec(`CREATE INDEX IF NOT EXISTS idx_moviedetails_search_vector
		ON moviedetails USING GIN(search_vector)`).Error; err != nil {
		return err
	}

	// ratings 表的 user_id 索引，加速 GetHistoryRate 查询
	if err := DefaultDB.Exec(`CREATE INDEX IF NOT EXISTS idx_ratings_user_id
		ON ratings(user_id)`).Error; err != nil {
		return err
	}

	// movierecommendation 表的复合索引，加速 MaybeInterested 查询
	if err := DefaultDB.Exec(`CREATE INDEX IF NOT EXISTS idx_movierecommendation_user_rating
		ON movierecommendation(user_id, rating DESC)`).Error; err != nil {
		return err
	}

	log.Println("Extra indexes created successfully")
	return nil
}

// 导入一个电影的数据,admin使用
// movieId,title,genres
// 1,Toy Story (1995),Adventure|Animation|Children|Comedy|Fantasy
func ImportMovie(dataFile string, tx *gorm.DB) error {
	open, err := os.Open(dataFile)
	if err != nil {
		return err
	}
	defer open.Close()

	// buff
	buffer := bufio.NewReader(open)
	data := csv.NewReader(buffer)
	data.LazyQuotes = true

	_, err = data.Read() // read header
	if err != nil {
		return fmt.Errorf("读取标题失败: %v", err.Error())
	}

	allGenres := make(map[string]src.Genre)

	batches := 100
	movies := make([]src.Movie, 0)

	for {
		record, err := data.Read()
		if err == io.EOF {
			//
			if len(movies) != 0 {
				cur_tx := tx.Begin()
				cur_err := createBatchMovie(&movies, tx)
				if cur_err != nil {
					cur_tx.Rollback()
					return cur_err
				}
				cur_tx.Commit()
			}
			break
		} else if err != nil {
			return fmt.Errorf("save failed: %v", err.Error())
		}
		if len(record) != 3 {
			log.Printf("not import movie %v", record)
			continue
		}
		movie, err := parseMovie(record)
		if err != nil {
			return fmt.Errorf("Error parsing movie %v: %v", *movie, err.Error())
		}

		// 添加genre //在函数里边设置一个map记录genre，避免每次查询genre和db通讯
		genresStr := strings.Split(record[2], "|")
		for _, g := range genresStr {
			if g == "(no genres listed)" || g == "" {
				continue
			}
			// 记录genre
			if _, ok := allGenres[g]; !ok {
				genre := src.Genre{Name: g}
				tx.FirstOrCreate(&genre, &src.Genre{Name: g})
				allGenres[g] = genre
			}
			movie.Genres = append(movie.Genres, allGenres[g])
		}
		//result := tx.Clauses(clause.OnConflict{
		//	Columns:   []clause.Column{{Name: "id"}, {Name: "title"}, {Name: "year"}},
		//	DoUpdates: clause.AssignmentColumns([]string{"genres"}),
		//}).Save(movie)
		movies = append(movies, *movie)
		if len(movies) >= batches {
			cur_tx := tx.Begin()
			err = createBatchMovie(&movies, tx)
			if err != nil {
				cur_tx.Rollback()
				return err
			}
			cur_tx.Commit()
		}
	}
	return nil
}

func createBatchMovie(movies *[]src.Movie, tx *gorm.DB) error {
	result := tx.Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "id"}, {Name: "title"}, {Name: "year"}},
		DoNothing: true,
	}).CreateInBatches(movies, len(*movies))
	if result.Error != nil {
		return result.Error
	}
	if len(*movies) > 0 {
		*movies = (*movies)[:0]
	}
	return nil
}

func parseMovie(info []string) (*src.Movie, error) {
	movieId, err := strconv.Atoi(info[0])
	if err != nil {
		log.Println("Error converting movie id to int")
		return nil, err
	}

	// 名称 和 id
	titleLen := len(info[1])
	title := info[1]
	year := 0
	if titleLen > 6 && info[1][titleLen-6] == '(' && info[1][titleLen-1] == ')' {
		yearStr := info[1][titleLen-5 : titleLen-1]
		title = info[1][:titleLen-6]
		year, _ = strconv.Atoi(yearStr)
	}

	movie := src.Movie{
		ID:     uint(movieId),
		Title:  title,
		Year:   year,
		Genres: make([]src.Genre, 0),
	}
	return &movie, nil
}

// userId,movieId,rating,timestamp
// 1,296,5.0,1147880044
func ImportRatings(path string, tx *gorm.DB) error {
	file, err := os.Open(path)
	if err != nil {
		return fmt.Errorf("open file %v: %v", path, err.Error())
	}

	defer file.Close()
	reader := bufio.NewReader(file)
	data := csv.NewReader(reader)

	// read header
	_, err = data.Read()
	if err != nil {
		return fmt.Errorf("read header failed: %v", err.Error())
	}
	batches := 100
	users := make(map[uint]src.User)
	ratings := make([]src.Rating, 0)
	for {
		record, err := data.Read()
		if err == io.EOF {
			if len(ratings) != 0 {
				cur_tx := tx.Begin()
				cur_err := createBatchRatings(&ratings, tx)
				if cur_err != nil {
					cur_tx.Rollback()
					return cur_err
				}
				cur_tx.Commit()
				return cur_err
			}
			break
		} else if err != nil {
			return fmt.Errorf("save rate failed: %v", err.Error())
		}
		rate, err := parseRating(record, users, tx)
		if err != nil {
			return fmt.Errorf("parse ratings failed: %v", err.Error())
		}
		ratings = append(ratings, *rate)
		if len(ratings) >= batches {
			cur_tx := tx.Begin()
			err = createBatchRatings(&ratings, tx)
			if err != nil {
				cur_tx.Rollback()
				return err
			}
			cur_tx.Commit()
		}
	}
	return nil
}

func parseRating(info []string, users map[uint]src.User, tx *gorm.DB) (*src.Rating, error) {
	userId, err := strconv.Atoi(info[0])
	if err != nil {
		return nil, fmt.Errorf("Error converting user id to int: %v", err.Error())
	}
	movieId, err := strconv.Atoi(info[1])
	if err != nil {
		return nil, fmt.Errorf("Error converting movie id to int: %v", err.Error())
	}
	rate64, err := strconv.ParseFloat(info[2], 32)
	if err != nil {
		return nil, fmt.Errorf("Error converting rate to int: %v", err.Error())
	}
	rate := float32(rate64)

	// 定义时间格式布局
	// 解析时间字符串
	layout := "2006-01-02 15:04:05"
	t, err := time.Parse(layout, info[3])
	if err != nil {
		return nil, fmt.Errorf("Error converting time: %v", err.Error())
	}

	// 查看用户是否存在
	if _, ok := users[uint(userId)]; !ok {
		userInfo := src.User{
			ID:       uint(userId),
			Name:     fmt.Sprintf("user_%d", userId),
			Password: fmt.Sprintf("password_%d", userId),
		}
		tx.FirstOrCreate(&userInfo, &userInfo)
		users[uint(userId)] = userInfo
	}
	// user是否插入
	oneRate := &src.Rating{
		UserId:      uint(userId),
		MovieId:     uint(movieId),
		RatingScore: rate,
		Time:        t,
	}
	return oneRate, nil
}

func createBatchRatings(ratings *[]src.Rating, tx *gorm.DB) error {
	result := tx.Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "user_id"}, {Name: "movie_id"}},
		DoUpdates: clause.AssignmentColumns([]string{"rating_score", "time"}),
	}).CreateInBatches(ratings, len(*ratings))
	if result.Error != nil {
		return result.Error
	}
	*ratings = (*ratings)[:0]
	return nil
}

// userId,movieId,tag,timestamp
// 15,339,"classic",1138537770
func ImportTags(dataFile string, tx *gorm.DB) error {
	file, err := os.Open(dataFile)
	if err != nil {
		return fmt.Errorf("open file %v: %v", dataFile, err.Error())
	}
	defer file.Close()
	reader := bufio.NewReader(file)
	data := csv.NewReader(reader)
	data.LazyQuotes = true
	_, err = data.Read()
	if err != nil {
		return fmt.Errorf("read header failed: %v", err.Error())
	}
	batches := 100
	tags := make([]src.Tag, 0)

	for {
		record, err := data.Read()
		if err == io.EOF {
			if len(tags) != 0 {
				cur_tx := tx.Begin()
				cur_err := createBatchTags(&tags, tx)
				if cur_err != nil {
					cur_tx.Rollback()
					return cur_err
				}
				cur_tx.Commit()
				return cur_err
			}
			return nil
		} else if err != nil {
			return fmt.Errorf("save failed: %v", err.Error())
		}
		tag, err := parseTags(record)
		if err != nil {
			return fmt.Errorf("parse tags failed: %v", err.Error())
		}
		tags = append(tags, *tag)
		if len(tags) >= batches {
			cur_tx := tx.Begin()
			err := createBatchTags(&tags, tx)
			if err != nil {
				cur_tx.Rollback()
				return err
			}
			cur_tx.Commit()
		}
	}
}

func parseTags(info []string) (*src.Tag, error) {
	userId, err := strconv.Atoi(info[0])
	if err != nil {
		return nil, fmt.Errorf("Error converting user id to int: %v", err.Error())
	}
	movieId, err := strconv.Atoi(info[1])
	if err != nil {
		return nil, fmt.Errorf("Error converting movie id to int: %v", err.Error())
	}
	layout := "2011/1/8 20:28:08"
	t, err := time.Parse(layout, info[3])
	tag := &src.Tag{
		UserID:  uint(userId),
		MovieID: uint(movieId),
		Time:    t,
		Tag:     info[2],
	}
	return tag, nil
}

func createBatchTags(tags *[]src.Tag, tx *gorm.DB) error {
	result := tx.Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "user_id"}, {Name: "movie_id"}, {Name: "tag"}, {Name: "id"}},
		DoUpdates: clause.AssignmentColumns([]string{"time"}),
	}).CreateInBatches(tags, len(*tags))
	if result.Error != nil {
		return result.Error
	}
	*tags = (*tags)[:0]
	return nil
}

// tagId,tag
// 1,007
func ImportGTags(dataFile string, tx *gorm.DB) error {
	file, err := os.Open(dataFile)
	if err != nil {
		return fmt.Errorf("open file %v: %v", dataFile, err.Error())
	}
	defer file.Close()
	reader := bufio.NewReader(file)
	data := csv.NewReader(reader)
	data.LazyQuotes = true

	_, err = data.Read()
	if err != nil {
		return fmt.Errorf("read header failed: %v", err.Error())
	}
	batches := 100
	gTags := make([]src.GTag, 0)

	for {
		record, err := data.Read()
		if err == io.EOF {
			if len(gTags) != 0 {
				cur_tx := tx.Begin()
				cur_err := createBatchGTags(&gTags, tx)
				if cur_err != nil {
					cur_tx.Rollback()
					break
				}
				cur_tx.Commit()
				return cur_err
			}
		} else if err != nil {
			return fmt.Errorf("save failed: %v", err.Error())
		}
		gTag, err := parseGTag(record)
		if err != nil {
			return fmt.Errorf("parse gtag failed: %v", err.Error())
		}
		gTags = append(gTags, *gTag)
		if len(gTags) >= batches {
			cur_tx := tx.Begin()
			cur_err := createBatchGTags(&gTags, tx)
			if cur_err != nil {
				cur_tx.Rollback()
				break
			}
			cur_tx.Commit()
		}
	}
	return nil
}

func parseGTag(info []string) (*src.GTag, error) {
	id, err := strconv.Atoi(info[0])
	if err != nil {
		return nil, fmt.Errorf("Error converting user id to int: %v", err.Error())
	}
	gTag := &src.GTag{
		ID:   uint(id),
		Name: info[1],
	}
	return gTag, nil
}

func createBatchGTags(gTags *[]src.GTag, tx *gorm.DB) error {
	result := tx.CreateInBatches(gTags, len(*gTags))
	if result.Error != nil {
		return result.Error
	}
	*gTags = (*gTags)[:0]
	return nil
}

// movieId,tagId,relevance
// 1,1,0.8
func ImportGTagScore(dataFile string, tx *gorm.DB) error {
	file, err := os.Open(dataFile)
	if err != nil {
		return fmt.Errorf("open file %v: %v", dataFile, err.Error())
	}
	defer file.Close()
	reader := bufio.NewReader(file)
	data := csv.NewReader(reader)
	_, err = data.Read()
	if err != nil {
		return fmt.Errorf("read header failed: %v", err.Error())
	}
	batches := 100
	gTagScores := make([]src.GTagScore, 0)

	for {
		record, err := data.Read()
		if err == io.EOF {
			if len(gTagScores) != batches {
				cur_tx := tx.Begin()
				cur_err := createBatchGTagScore(&gTagScores, tx)
				if cur_err != nil {
					cur_tx.Rollback()
					return cur_err
				}
				cur_tx.Commit()
				return cur_err
			}
			break
		} else if err != nil {
			return fmt.Errorf("save failed: %v", err.Error())
		}
		gTagScore, err := parseGTagScore(record)
		if err != nil {
			return fmt.Errorf("parse gtag score failed: %v", err.Error())
		}
		gTagScores = append(gTagScores, *gTagScore)
		if len(gTagScores) >= batches {
			cur_tx := tx.Begin()
			cur_err := createBatchGTagScore(&gTagScores, tx)
			if cur_err != nil {
				cur_tx.Rollback()
				return cur_err
			}
			cur_tx.Commit()
		}
	}
	return nil
}

func parseGTagScore(info []string) (*src.GTagScore, error) {
	movieId, err := strconv.Atoi(info[0])
	if err != nil {
		return nil, fmt.Errorf("Error converting movie id to int: %v", err.Error())
	}
	tagId, err := strconv.Atoi(info[1])
	if err != nil {
		return nil, fmt.Errorf("Error converting tag id to int: %v", err.Error())
	}
	rev, err := strconv.ParseFloat(info[2], 64)
	if err != nil {
		return nil, fmt.Errorf("Error converting revision to int: %v", err.Error())
	}
	return &src.GTagScore{
		MovieId:   uint(movieId),
		GTagId:    uint(tagId),
		Relevance: rev,
	}, nil
}

func createBatchGTagScore(gTagScores *[]src.GTagScore, tx *gorm.DB) error {
	result := tx.Clauses(clause.OnConflict{
		Columns:   []clause.Column{{Name: "movie_id"}, {Name: "g_tag_id"}},
		DoUpdates: clause.AssignmentColumns([]string{"relevance"}),
	}).CreateInBatches(gTagScores, len(*gTagScores))
	if result.Error != nil {
		return result.Error
	}
	*gTagScores = (*gTagScores)[:0]
	return nil
}
