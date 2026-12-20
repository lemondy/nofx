package auth

import (
	"fmt"
	"github.com/google/uuid"
	"log"
	"sync"
	"time"

	"github.com/golang-jwt/jwt/v5"
	"golang.org/x/crypto/bcrypt"
)

// JWTSecret is the JWT secret key, will be dynamically set from config.
// External callers should prefer SetJWTSecret/GetJWTSecret for concurrent access.
var JWTSecret []byte

var jwtConfigMu sync.RWMutex

// tokenBlacklist for logged out tokens (memory only, cleaned by expiration time)
var tokenBlacklist = struct {
	sync.RWMutex
	items map[string]time.Time
}{items: make(map[string]time.Time)}

// maxBlacklistEntries is the maximum capacity threshold for blacklist
const maxBlacklistEntries = 100_000

// jwtTTL is the login-token lifetime; default 7 days, overridable via
// JWT_TTL_HOURS (wired through config.SetJWTTTL at startup).
var jwtTTL = 7 * 24 * time.Hour

// SetJWTSecret sets the JWT secret key
func SetJWTSecret(secret string) {
	jwtConfigMu.Lock()
	JWTSecret = []byte(secret)
	jwtConfigMu.Unlock()
}

// GetJWTSecret returns a copy of the configured JWT secret key.
func GetJWTSecret() []byte {
	jwtConfigMu.RLock()
	defer jwtConfigMu.RUnlock()
	if len(JWTSecret) == 0 {
		return nil
	}
	secret := make([]byte, len(JWTSecret))
	copy(secret, JWTSecret)
	return secret
}

// SetJWTTTL sets the login-token lifetime; non-positive values are ignored
func SetJWTTTL(d time.Duration) {
	if d > 0 {
		jwtConfigMu.Lock()
		jwtTTL = d
		jwtConfigMu.Unlock()
	}
}

// BlacklistToken adds token to blacklist until expiration
func BlacklistToken(token string, exp time.Time) {
	tokenBlacklist.Lock()
	defer tokenBlacklist.Unlock()
	tokenBlacklist.items[token] = exp

	// If exceeds capacity threshold, perform expired cleanup; if still over limit, log warning
	if len(tokenBlacklist.items) > maxBlacklistEntries {
		now := time.Now()
		for t, e := range tokenBlacklist.items {
			if now.After(e) {
				delete(tokenBlacklist.items, t)
			}
		}
		if len(tokenBlacklist.items) > maxBlacklistEntries {
			log.Printf("auth: token blacklist size (%d) exceeds limit (%d) after sweep; consider reducing JWT TTL or using a shared persistent store",
				len(tokenBlacklist.items), maxBlacklistEntries)
		}
	}
}

// IsTokenBlacklisted checks if token is in blacklist (auto cleanup on expiration)
func IsTokenBlacklisted(token string) bool {
	tokenBlacklist.RLock()
	exp, ok := tokenBlacklist.items[token]
	tokenBlacklist.RUnlock()
	if !ok {
		return false
	}
	if !time.Now().After(exp) {
		return true
	}

	tokenBlacklist.Lock()
	defer tokenBlacklist.Unlock()
	if curExp, exists := tokenBlacklist.items[token]; exists {
		if time.Now().After(curExp) {
			delete(tokenBlacklist.items, token)
			return false
		}
		return true
	}
	return false
}

// Claims represents JWT claims
type Claims struct {
	UserID       string `json:"user_id"`
	Email        string `json:"email"`
	TokenVersion int    `json:"token_version"`
	jwt.RegisteredClaims
}

// HashPassword hashes the password
func HashPassword(password string) (string, error) {
	bytes, err := bcrypt.GenerateFromPassword([]byte(password), bcrypt.DefaultCost)
	return string(bytes), err
}

// CheckPassword verifies the password
func CheckPassword(password, hash string) bool {
	err := bcrypt.CompareHashAndPassword([]byte(hash), []byte(password))
	return err == nil
}

// GenerateJWT generates JWT token
func GenerateJWT(userID, email string) (string, error) {
	return GenerateJWTWithVersion(userID, email, 0)
}

func GenerateJWTWithVersion(userID, email string, version int) (string, error) {
	jwtConfigMu.RLock()
	secret := append([]byte(nil), JWTSecret...)
	ttl := jwtTTL
	jwtConfigMu.RUnlock()

	if len(secret) == 0 {
		return "", fmt.Errorf("JWT secret not configured")
	}
	claims := Claims{
		UserID:       userID,
		Email:        email,
		TokenVersion: version,
		RegisteredClaims: jwt.RegisteredClaims{
			ExpiresAt: jwt.NewNumericDate(time.Now().Add(ttl)),
			IssuedAt:  jwt.NewNumericDate(time.Now()),
			NotBefore: jwt.NewNumericDate(time.Now()),
			Issuer:    "nofxAI",
			ID:        uuid.NewString(),
		},
	}

	token := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	return token.SignedString(secret)
}

// ValidateJWT validates JWT token
func ValidateJWT(tokenString string) (*Claims, error) {
	token, err := jwt.ParseWithClaims(tokenString, &Claims{}, func(token *jwt.Token) (interface{}, error) {
		if _, ok := token.Method.(*jwt.SigningMethodHMAC); !ok {
			return nil, fmt.Errorf("unexpected signing method: %v", token.Header["alg"])
		}
		return GetJWTSecret(), nil
	}, jwt.WithValidMethods([]string{"HS256"}), jwt.WithIssuer("nofxAI"), jwt.WithExpirationRequired(), jwt.WithIssuedAt())

	if err != nil {
		return nil, err
	}

	if claims, ok := token.Claims.(*Claims); ok && token.Valid && claims.UserID != "" {
		return claims, nil
	}

	return nil, fmt.Errorf("invalid token")
}
