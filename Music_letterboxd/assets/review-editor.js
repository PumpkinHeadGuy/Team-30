(function (global) {
    global.createReviewEditor = function ({ onSaved } = {}) {
        const root = document.getElementById("review-editor-root");
        if (!root) {
            throw new Error("The shared review editor mount is missing.");
        }

        root.innerHTML = `
            <div class="review-editor-backdrop" id="reviewBackdrop" hidden>
                <section class="review-editor-dialog" role="dialog" aria-modal="true"
                    aria-labelledby="reviewModalTitle">
                    <header class="review-editor-header">
                        <h2 id="reviewModalTitle">I listened to...</h2>
                        <button class="review-editor-close" type="button"
                            id="closeReviewButton" aria-label="Close review">&times;</button>
                    </header>
                    <div class="review-editor-content">
                        <div class="review-editor-cover">
                            <img id="reviewAlbumCover" alt="" hidden>
                            <span class="review-editor-cover-placeholder"
                                id="reviewCoverPlaceholder" aria-hidden="true">♪</span>
                        </div>
                        <div class="review-editor-details">
                            <h3 id="reviewAlbumTitle">Album title</h3>
                            <p id="reviewAlbumArtist">Artist name</p>
                            <p id="reviewAlbumYear">Release year</p>
                            <label for="listenedAt">Listened on</label>
                            <input type="date" id="listenedAt">
                            <label for="reviewText">Review (optional)</label>
                            <textarea id="reviewText" maxlength="5000"
                                placeholder="Add a review"></textarea>
                            <div class="review-editor-options">
                                <div class="review-editor-rating">
                                    <span>Rating</span>
                                    <div class="review-editor-stars" role="group"
                                        aria-label="Choose a rating">
                                        <button class="review-editor-clear-rating"
                                            type="button" data-star="0"
                                            aria-label="Clear rating" hidden>×</button>
                                        <button type="button" data-star="1"
                                            aria-label="1 star">★</button>
                                        <button type="button" data-star="2"
                                            aria-label="2 stars">★</button>
                                        <button type="button" data-star="3"
                                            aria-label="3 stars">★</button>
                                        <button type="button" data-star="4"
                                            aria-label="4 stars">★</button>
                                        <button type="button" data-star="5"
                                            aria-label="5 stars">★</button>
                                    </div>
                                </div>
                                <div class="review-editor-like">
                                    <span>Like</span>
                                    <button class="review-editor-heart" type="button"
                                        id="reviewHeart" aria-pressed="false"
                                        aria-label="Like this album">♥</button>
                                </div>
                            </div>
                        </div>
                    </div>
                    <footer class="review-editor-footer">
                        <p class="review-editor-status" id="reviewSaveStatus"
                            role="status" aria-live="polite"></p>
                        <button class="review-editor-cancel" type="button"
                            id="cancelReviewButton">Cancel</button>
                        <button class="review-editor-save" type="button"
                            id="saveReviewButton">Save</button>
                    </footer>
                </section>
            </div>
        `;

        const backdrop = root.querySelector("#reviewBackdrop");
        const closeButton = root.querySelector("#closeReviewButton");
        const cancelButton = root.querySelector("#cancelReviewButton");
        const saveButton = root.querySelector("#saveReviewButton");
        const title = root.querySelector("#reviewModalTitle");
        const albumTitle = root.querySelector("#reviewAlbumTitle");
        const albumArtist = root.querySelector("#reviewAlbumArtist");
        const albumYear = root.querySelector("#reviewAlbumYear");
        const cover = root.querySelector("#reviewAlbumCover");
        const coverPlaceholder = root.querySelector("#reviewCoverPlaceholder");
        const listenedAt = root.querySelector("#listenedAt");
        const reviewText = root.querySelector("#reviewText");
        const heart = root.querySelector("#reviewHeart");
        const status = root.querySelector("#reviewSaveStatus");
        const clearRatingButton = root.querySelector(".review-editor-clear-rating");
        const starButtons = root.querySelectorAll(".review-editor-stars button[data-star]:not(.review-editor-clear-rating)");

        let currentAlbum = null;
        let currentReview = null;
        let selectedRating = 0;
        let returnFocus = null;

        function setRating(rating) {
            selectedRating = rating;
            clearRatingButton.hidden = rating === 0;
            starButtons.forEach(button => {
                const star = Number(button.dataset.star);
                const fill = rating >= star ? 100 : rating >= star - 0.5 ? 50 : 0;
                button.style.setProperty("--star-fill", fill + "%");
                button.setAttribute("aria-pressed", String(fill > 0));
            });
        }

        function open(album, review = null, trigger = document.activeElement) {
            const normalizedAlbum = {
                id: album && (album.id || album.spotify_id || album.spotify_album_id),
                title: album && (album.title || album.album_name),
                artist: album && (album.artist || album.artist_name),
                release_year: album && album.release_year,
                album_cover_url: album && (album.album_cover_url || album.cover_url)
            };
            if (!normalizedAlbum.id) {
                throw new Error("Select an album before opening the review editor.");
            }

            currentAlbum = normalizedAlbum;
            currentReview = review;
            returnFocus = trigger && typeof trigger.focus === "function"
                ? trigger
                : document.activeElement;
            title.textContent = review ? "Edit review" : "I listened to...";
            albumTitle.textContent = normalizedAlbum.title || "Unknown album";
            albumArtist.textContent = normalizedAlbum.artist || "Unknown artist";
            albumYear.textContent = normalizedAlbum.release_year || "Release year unavailable";

            if (normalizedAlbum.album_cover_url) {
                cover.src = normalizedAlbum.album_cover_url;
                cover.alt = (normalizedAlbum.title || "Album") + " album cover";
                cover.hidden = false;
                coverPlaceholder.hidden = true;
            } else {
                cover.removeAttribute("src");
                cover.alt = "";
                cover.hidden = true;
                coverPlaceholder.hidden = false;
            }

            const today = new Date();
            listenedAt.max = [
                today.getFullYear(),
                String(today.getMonth() + 1).padStart(2, "0"),
                String(today.getDate()).padStart(2, "0")
            ].join("-");
            listenedAt.value = review
                ? review.listened_on || review.listened_at || review.listenedOn || ""
                : "";
            reviewText.value = review ? review.body || review.review || "" : "";
            heart.setAttribute("aria-pressed", String(Boolean(review && review.liked)));
            status.textContent = "";
            setRating(review ? Number(review.rating) || 0 : 0);
            backdrop.hidden = false;
            closeButton.focus();
        }

        function close() {
            backdrop.hidden = true;
            currentAlbum = null;
            currentReview = null;
            if (returnFocus && returnFocus.isConnected) {
                returnFocus.focus();
            }
            returnFocus = null;
        }

        async function save() {
            if (!currentAlbum || !currentAlbum.id) {
                status.textContent = "Select an album before saving.";
                return;
            }

            const album = currentAlbum;
            const payload = {
                spotify_album_id: album.id,
                album_name: album.title || "",
                artist_name: album.artist || "",
                release_year: album.release_year || "",
                cover_url: album.album_cover_url || null,
                rating: selectedRating || null,
                body: reviewText.value.trim(),
                liked: heart.getAttribute("aria-pressed") === "true",
                listened_on: listenedAt.value || null
            };

            saveButton.disabled = true;
            saveButton.textContent = "Saving...";
            status.textContent = "";
            try {
                const response = await fetch("/api/reviews", {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        "Accept": "application/json"
                    },
                    body: JSON.stringify(payload)
                });
                const data = await response.json();
                if (!response.ok) {
                    throw new Error(data.error || "Could not save your review.");
                }

                if (onSaved) {
                    await onSaved({
                        album,
                        data,
                        editing: Boolean(currentReview),
                        payload
                    });
                }
                close();
            } catch (error) {
                status.textContent = error.message || "Could not save your review.";
            } finally {
                saveButton.disabled = false;
                saveButton.textContent = "Save";
            }
        }

        closeButton.addEventListener("click", close);
        cancelButton.addEventListener("click", close);
        clearRatingButton.addEventListener("click", () => setRating(0));
        starButtons.forEach(button => {
            button.addEventListener("click", () => {
                const star = Number(button.dataset.star);
                setRating(selectedRating === star ? star - 0.5 : star);
            });
        });
        heart.addEventListener("click", () => {
            heart.setAttribute(
                "aria-pressed",
                String(heart.getAttribute("aria-pressed") !== "true")
            );
        });
        saveButton.addEventListener("click", save);
        backdrop.addEventListener("click", event => {
            if (event.target === backdrop) close();
        });
        document.addEventListener("keydown", event => {
            if (event.key === "Escape" && !backdrop.hidden) close();
        });

        return { open, close };
    };
})(window);
