package main

import (
	"fmt"
	"testing"
)

func TestGroupedCatalogAllowlist(t *testing.T) {
	group := func(key, items string) string {
		return fmt.Sprintf(`{"key":%q,"title":"Group","releases":[%s]}`, key, items)
	}
	release := func(id string) string {
		return fmt.Sprintf(`{"id":%q,"title":"Release"}`, id)
	}
	left := group("a", release("9"))
	right := group("b", release("123"))
	ids, err := catalogIDs([]byte("[" + left + "," + right + "]"))
	if err != nil || len(ids) != 2 || ids["123"] != 123 || ids["9"] != 9 {
		t.Fatalf("unexpected allowlist %v, %v", ids, err)
	}
	for _, invalid := range []string{
		"[]", "[" + release("9") + "]", "[" + group("BAD", release("9")) + "]",
		"[" + left + "," + group("a", release("123")) + "]",
		"[" + left + "," + group("b", release("9")) + "]",
		"[" + group("empty", "") + "]", "[" + group("a", release("01")) + "]",
		"[" + group("a", release("9223372036854775808")) + "]",
	} {
		if _, err := catalogIDs([]byte(invalid)); err == nil {
			t.Errorf("accepted invalid catalog %s", invalid)
		}
	}
}
