document.querySelectorAll(".account-avatar[data-username]").forEach(avatar => {
    avatar.textContent =
        avatar.dataset.username.trim().charAt(0).toUpperCase() || "?";
});
