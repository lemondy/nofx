package auth

import (
	"github.com/golang-jwt/jwt/v5"
	"sync"
	"testing"
	"time"
)

func TestJWTUniqueVersionIssuerAndExpiry(t *testing.T) {
	JWTSecret = []byte("unit-test-secret-at-least-32-characters")
	first, err := GenerateJWTWithVersion("u", "u@test.com", 3)
	if err != nil {
		t.Fatal(err)
	}
	second, err := GenerateJWTWithVersion("u", "u@test.com", 3)
	if err != nil {
		t.Fatal(err)
	}
	if first == second {
		t.Fatal("rapid logout/login can return the same revoked token")
	}
	claims, err := ValidateJWT(first)
	if err != nil || claims.TokenVersion != 3 || claims.ID == "" {
		t.Fatalf("%+v %v", claims, err)
	}
	for _, bad := range []Claims{
		{UserID: "u", RegisteredClaims: jwt.RegisteredClaims{Issuer: "foreign", ExpiresAt: jwt.NewNumericDate(time.Now().Add(time.Hour))}},
		{UserID: "u", RegisteredClaims: jwt.RegisteredClaims{Issuer: "nofxAI"}},
		{UserID: "u", RegisteredClaims: jwt.RegisteredClaims{Issuer: "nofxAI", ExpiresAt: jwt.NewNumericDate(time.Now().Add(-time.Hour))}},
	} {
		token, err := jwt.NewWithClaims(jwt.SigningMethodHS256, bad).SignedString(JWTSecret)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := ValidateJWT(token); err == nil {
			t.Fatal("invalid issuer/expiry accepted")
		}
	}
}

func TestJWTConfigAndBlacklistConcurrency(t *testing.T) {
	SetJWTSecret("concurrent-test-secret-at-least-32-bytes")
	SetJWTTTL(2 * time.Hour)

	activeTok := "active-tok-" + t.Name()
	expiredTok := "expired-tok-" + t.Name()
	BlacklistToken(activeTok, time.Now().Add(time.Minute))
	BlacklistToken(expiredTok, time.Now().Add(-time.Minute))
	t.Cleanup(func() {
		tokenBlacklist.Lock()
		delete(tokenBlacklist.items, activeTok)
		delete(tokenBlacklist.items, expiredTok)
		tokenBlacklist.Unlock()
	})

	if !IsTokenBlacklisted(activeTok) {
		t.Fatal("expected active token to be blacklisted")
	}
	if IsTokenBlacklisted(expiredTok) {
		t.Fatal("expected expired token not to be blacklisted")
	}

	var wg sync.WaitGroup
	for i := 0; i < 8; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for j := 0; j < 20; j++ {
				SetJWTSecret("concurrent-test-secret-at-least-32-bytes")
				SetJWTTTL(time.Hour)
				tok, err := GenerateJWTWithVersion("u", "u@test.com", 1)
				if err != nil {
					t.Errorf("GenerateJWTWithVersion: %v", err)
					return
				}
				if _, err := ValidateJWT(tok); err != nil {
					t.Errorf("ValidateJWT: %v", err)
					return
				}
				if !IsTokenBlacklisted(activeTok) {
					t.Errorf("active token unexpectedly unblacklisted")
					return
				}
				_ = IsTokenBlacklisted("missing-tok")
			}
		}()
	}
	wg.Wait()
}
