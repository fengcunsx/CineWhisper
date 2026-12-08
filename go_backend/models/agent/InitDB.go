package agent

import (
	"log"
	"movieAGI/go_backend/models/agent/src"
	"time"

	"gorm.io/driver/postgres"
	"gorm.io/gorm"
)

var DefaultDB *gorm.DB

func MigrateTables() (err error) {

	err = DefaultDB.AutoMigrate(
		&src.ConversationHistory{},
		&src.Theme{},
		&src.SessionProfile{},
		&src.UserProfile{},
	)
	if err != nil {
		log.Println("Error migrating tables")
	}

	return nil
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
