package src

import (
	"context"
	"fmt"
	"time"

	"golang.org/x/crypto/bcrypt"
	"gorm.io/gorm"
)

// User 用户信息，数据当中只给了用户的id，所以我们就只记录id
type User struct {
	ID       uint   `gorm:"primary_key;auto_increment"`
	Name     string `gorm:"type:varchar(20);unique;not null"`
	Password string `gorm:"type:varchar(100);not null"`
	Email    string `gorm:"type:varchar(20);"`
	// 这里不自动迁移的设置外键表
	// 考虑添加评价
	Ratings []Rating
	// 考虑添加自由评价
	Tags []Tag
}

// 用户名查询用户Id
func GetUserID(name string, tx *gorm.DB) (uint, error) {
	var userId uint
	result := tx.Model(&User{}).Where("name = ?", name).Select("id").First(&userId)
	if result.Error != nil {
		return 0, fmt.Errorf("error getting user id: %s", result.Error)
	}
	return userId, nil
}

// 注册用户
func RegisterUser(name, password, email string, tx *gorm.DB, ctx context.Context) (uint, error) {
	ctx, cancel := context.WithTimeout(ctx, time.Second*60)
	defer cancel()

	// Hash the password with bcrypt
	hashedPassword, err := bcrypt.GenerateFromPassword([]byte(password), bcrypt.DefaultCost)
	if err != nil {
		return 0, fmt.Errorf("failed to hash password: %v", err)
	}

	user := User{Name: name, Password: string(hashedPassword), Email: email}

	result := tx.WithContext(ctx).Create(&user)
	if result.Error != nil {
		return 0, fmt.Errorf("user register falult: %v", result.Error)
	}
	return user.ID, nil
}

// 登录用户

// 查看用户是否存在
func UserExists(ids []uint, db *gorm.DB) (bool, error) {

	var count int64
	result := db.Model(&User{}).Where("id in ?", ids).Count(&count)
	if result.Error != nil {
		return false, result.Error
	}
	return count == int64(len(ids)), nil
}

// 查看用户是否存在
func UserNameExists(names []string, db *gorm.DB) (bool, error) {
	var count int64
	result := db.Model(&User{}).Where("name in ?", names).Count(&count)
	if result.Error != nil {
		return false, result.Error
	}
	return count == int64(len(names)), nil
}

// 查询用户
func LogIN(name string, password string, db *gorm.DB) (uint, string, string, error) {
	var user User
	result := db.Where("name = ?", name).First(&user)
	if result.Error != nil {
		return 0, "", "", result.Error
	}

	// Verify password with bcrypt
	if err := bcrypt.CompareHashAndPassword([]byte(user.Password), []byte(password)); err != nil {
		return 0, "", "", fmt.Errorf("invalid password")
	}

	return user.ID, user.Name, user.Email, nil
}

// 查询历史评分
func UserGetRatings(id uint, tx *gorm.DB) ([]Rating, error) {
	ratings := make([]Rating, 0)
	result := tx.Preload("ratings").Where("user_id = ?", id).Find(&ratings)
	if result.Error != nil {
		return nil, result.Error
	}
	return ratings, nil
}
