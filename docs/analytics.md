# Analytics tab

Open the panel and tap **Analytics**. Pick a period at the top; it applies to everything below it.

## Turn it on (once)
1. Supabase SQL Editor: run `migrations/0007_analytics.sql`.
2. Upload the changed files to GitHub. Render deploys them.
3. Open Analytics and tap **Refresh**.

If the page says the token needs `instagram_manage_insights`: Meta Business Settings → System users → your user →
Generate new token → tick `instagram_manage_insights` **along with every permission you already use** →
put the new token in Render as `IG_ACCESS_TOKEN`. Likes and comments work without it; views, reach, saves,
shares and watch time don't.

## Where the numbers come from
- **Reels**: Instagram, for your latest 60 reels, every 6 hours and when you tap Refresh. They are totals since the
  reel was posted, so an older reel has had more time; compare **Engagement** to be fair to new ones.
  Instagram can be up to 48 hours behind.
- **Followers**: one count saved per day from the first sync. Instagram gives no history.
- **Follows via bot**: people who were asked to follow, then followed and got the resource. Instagram doesn't
  report followers per reel, so this is the only follower number that can be tied to a reel.
- **Automation**: this app's own database, so it is live and covers everything since the bot started.
  Deleting or resetting a contact also removes them from these numbers.

## Facebook
Tap **Facebook** at the top. It shows the Page in `FB_PAGE_ID`.

1. Supabase SQL Editor: run `migrations/0008_facebook_analytics.sql`.
2. If the page says the token needs `read_insights`: make a new Page token the way `docs/facebook-comments.md` step 1
   describes, with `read_insights` ticked **along with the five permissions listed there**, and put it in Render as
   `FB_PAGE_TOKEN`. Reactions, comments and shares work without it; views, viewers and clicks don't.

- **Posts**: your latest 60 Page posts, every 6 hours and when you tap Refresh. Facebook has no saves for Page posts,
  and shares views only for Pages with 100 or more likes.
- **Answered by bot**: comments on that post the bot replied to.
- **Automation**: comments received and answered per day, results per keyword, busiest hours. There is no DM part
  because the bot doesn't send DMs on Facebook.
