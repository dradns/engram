package store

import (
	"context"
	"testing"
	"time"

	"gorm.io/gorm"

	"git.nite07.com/nite/engram/internal/apkg"
)

// sharedOriginPackage is the note type shape the production snapshot carries: two clones of one
// source ("PT-BR Vocabulary v1" and "ES Vocabulary v1") that share the same Anki original_id.
// Engram stores the origin as anki_origin.notetype_id, so the origin alone cannot tell them apart.
func sharedOriginPackage() *apkg.Package {
	return &apkg.Package{NoteTypes: []apkg.NoteType{
		{
			ID: 10, Name: "Roman PT-BR Vocabulary v1", OriginalID: 1429625767,
			Fields:    []apkg.Field{{Ord: 0, Name: "Spanish"}, {Ord: 1, Name: "PT-BR"}},
			Templates: []apkg.Template{{Ord: 0, Name: "Card 1", QFormat: "{{Spanish}}", AFormat: "{{PT-BR}}"}},
		},
		{
			ID: 11, Name: "Roman ES Vocabulary v1", OriginalID: 1429625767,
			Fields:    []apkg.Field{{Ord: 0, Name: "Spanish"}, {Ord: 1, Name: "ES"}},
			Templates: []apkg.Template{{Ord: 0, Name: "Card 1", QFormat: "{{Spanish}}", AFormat: "{{ES}}"}},
		},
	}}
}

func seedIdentityDeck(t *testing.T, db *gorm.DB, ownerID uint64) uint64 {
	t.Helper()
	presetID := seedPresetRow(t, db, ownerID)
	d := Deck{OwnerUserID: ownerID, Name: "identity", PresetID: presetID, CreatedAt: time.Now().UTC()}
	if err := db.Create(&d).Error; err != nil {
		t.Fatalf("create deck: %v", err)
	}
	return d.ID
}

func noteTypeCount(t *testing.T, db *gorm.DB, deckID uint64) int {
	t.Helper()
	types, err := NewNoteTypeStore(db).ListByDeck(context.Background(), deckID)
	if err != nil {
		t.Fatalf("list note types: %v", err)
	}
	return len(types)
}

func noteTypesByName(t *testing.T, db *gorm.DB, deckID uint64) map[string]NoteType {
	t.Helper()
	types, err := NewNoteTypeStore(db).ListByDeck(context.Background(), deckID)
	if err != nil {
		t.Fatalf("list note types: %v", err)
	}
	out := make(map[string]NoteType, len(types))
	for _, nt := range types {
		out[nt.Name] = nt
	}
	return out
}

// TestAnkiNoteTypeIdentityKeepsSharedOriginClonesApart pins the defect a re-import exposed on the
// production snapshot: two Anki note types with one original_id were matched by origin alone, so the
// second import reused the first type's row, overwrote it and created a copy. Matching by
// (origin, name) has to resolve each clone to its own row and keep both ids across a second import.
func TestAnkiNoteTypeIdentityKeepsSharedOriginClonesApart(t *testing.T) {
	for driver, db := range packageDatabases(t) {
		t.Run(driver, func(t *testing.T) {
			ctx := context.Background()
			owner := seedUsers(t, db, "nt_shared_origin_"+driver)[0]
			deckID := seedIdentityDeck(t, db, owner)
			pkg := sharedOriginPackage()

			first, pruned, err := resolvePackageNoteTypes(ctx, db, deckID, pkg)
			if err != nil {
				t.Fatalf("first resolve: %v", err)
			}
			if pruned != 0 {
				t.Fatalf("first resolve pruned %d note types, want 0", pruned)
			}
			if first[10] == nil || first[11] == nil {
				t.Fatalf("first resolve did not map both package note types: %+v", first)
			}
			if first[10].ID == first[11].ID {
				t.Fatalf("both clones resolved to note type %d, want two rows", first[10].ID)
			}
			if got := first[10].Name; got != "Roman PT-BR Vocabulary v1" {
				t.Fatalf("package type 10 resolved as %q", got)
			}
			if got := first[11].Name; got != "Roman ES Vocabulary v1" {
				t.Fatalf("package type 11 resolved as %q", got)
			}

			second, pruned, err := resolvePackageNoteTypes(ctx, db, deckID, pkg)
			if err != nil {
				t.Fatalf("re-import resolve: %v", err)
			}
			if pruned != 0 {
				t.Fatalf("re-import pruned %d note types, want 0", pruned)
			}
			if second[10].ID != first[10].ID || second[11].ID != first[11].ID {
				t.Fatalf("re-import moved the clones: got %d/%d, want %d/%d",
					second[10].ID, second[11].ID, first[10].ID, first[11].ID)
			}
			if got := len(noteTypesByName(t, db, deckID)); got != 2 {
				t.Fatalf("%d note types after re-import, want 2", got)
			}
		})
	}
}

// TestAnkiReimportPrunesEmptyDuplicateNoteType replays the damaged state a re-import left behind
// before the identity fix: a duplicate row of one type with no notes. The next import resolves the
// type onto the newest row (the one the earlier import moved the notes to) and removes the empty copy,
// so the note-type library converges back to one row per type and stays there.
func TestAnkiReimportPrunesEmptyDuplicateNoteType(t *testing.T) {
	for driver, db := range packageDatabases(t) {
		t.Run(driver, func(t *testing.T) {
			ctx := context.Background()
			owner := seedUsers(t, db, "nt_prune_"+driver)[0]
			deckID := seedIdentityDeck(t, db, owner)

			onlyPT := &apkg.Package{NoteTypes: sharedOriginPackage().NoteTypes[:1]}
			if _, _, err := resolvePackageNoteTypes(ctx, db, deckID, onlyPT); err != nil {
				t.Fatalf("first resolve: %v", err)
			}
			original := noteTypesByName(t, db, deckID)["Roman PT-BR Vocabulary v1"]
			cfg, err := original.Config()
			if err != nil {
				t.Fatalf("decode original config: %v", err)
			}

			// The shape the defect produced: a second row with the same origin, name and config.
			duplicate := NoteType{DeckID: deckID, Name: original.Name, CreatedAt: time.Now().UTC(), UpdatedAt: time.Now().UTC()}
			if err := NewNoteTypeStore(db).Create(ctx, &duplicate, cfg); err != nil {
				t.Fatalf("create duplicate note type: %v", err)
			}
			if got := noteTypeCount(t, db, deckID); got != 2 {
				t.Fatalf("%d note types before the repairing import, want 2", got)
			}

			second, pruned, err := resolvePackageNoteTypes(ctx, db, deckID, sharedOriginPackage())
			if err != nil {
				t.Fatalf("repairing resolve: %v", err)
			}
			if pruned != 1 {
				t.Fatalf("pruned = %d, want 1", pruned)
			}
			// The newest row is the one a buggy re-import would have moved the notes to, so the
			// package type keeps resolving to it; the empty original copy is the pruned row.
			if second[10].ID != duplicate.ID {
				t.Fatalf("package type resolved to note type %d, want the newest row %d", second[10].ID, duplicate.ID)
			}
			names := noteTypesByName(t, db, deckID)
			if len(names) != 2 {
				t.Fatalf("%d note types after pruning, want 2 (%v)", len(names), names)
			}
			if _, ok := names[original.Name]; !ok {
				t.Fatalf("the surviving PT-BR type is missing: %v", names)
			}

			third, pruned, err := resolvePackageNoteTypes(ctx, db, deckID, sharedOriginPackage())
			if err != nil {
				t.Fatalf("idempotency resolve: %v", err)
			}
			if pruned != 0 {
				t.Fatalf("second repair pruned %d note types, want 0", pruned)
			}
			if third[10].ID != second[10].ID || third[11].ID != second[11].ID {
				t.Fatalf("resolve churned after repairing: %d/%d then %d/%d",
					second[10].ID, second[11].ID, third[10].ID, third[11].ID)
			}
		})
	}
}

// TestAnkiReimportKeepsDuplicateNoteTypeWithNotes pins the safety rule: a duplicate that still holds
// notes is never pruned by an import, so a repair cannot throw away a row a note points at.
func TestAnkiReimportKeepsDuplicateNoteTypeWithNotes(t *testing.T) {
	for driver, db := range packageDatabases(t) {
		t.Run(driver, func(t *testing.T) {
			ctx := context.Background()
			owner := seedUsers(t, db, "nt_prune_notes_"+driver)[0]
			deckID := seedIdentityDeck(t, db, owner)

			onlyPT := &apkg.Package{NoteTypes: sharedOriginPackage().NoteTypes[:1]}
			if _, _, err := resolvePackageNoteTypes(ctx, db, deckID, onlyPT); err != nil {
				t.Fatalf("first resolve: %v", err)
			}
			original := noteTypesByName(t, db, deckID)["Roman PT-BR Vocabulary v1"]
			cfg, err := original.Config()
			if err != nil {
				t.Fatalf("decode original config: %v", err)
			}
			duplicate := NoteType{DeckID: deckID, Name: original.Name, CreatedAt: time.Now().UTC(), UpdatedAt: time.Now().UTC()}
			if err := NewNoteTypeStore(db).Create(ctx, &duplicate, cfg); err != nil {
				t.Fatalf("create duplicate note type: %v", err)
			}
			// A note the older copy owns: the import must leave that row alone.
			note := Note{
				PublicID: NewPublicID(), DeckID: deckID, NoteTypeID: Ptr(original.ID),
				FieldsJSON: `{"f0":"hola","f1":"olá"}`, TagsJSON: "[]", CreatedAt: time.Now().UTC(),
			}
			if err := db.Create(&note).Error; err != nil {
				t.Fatalf("create note on the older copy: %v", err)
			}

			_, pruned, err := resolvePackageNoteTypes(ctx, db, deckID, sharedOriginPackage())
			if err != nil {
				t.Fatalf("resolve with a used duplicate: %v", err)
			}
			if pruned != 0 {
				t.Fatalf("pruned = %d, want 0 while the duplicate holds a note", pruned)
			}
			if _, err := NewNoteTypeStore(db).ByID(ctx, original.ID); err != nil {
				t.Fatalf("the note-holding duplicate was removed: %v", err)
			}
		})
	}
}
