import pandas as pd

def is_new(token, mentions_df, current_time):
    last_7d = current_time - pd.Timedelta(days=7)
    recent_mentions = mentions_df[
        (mentions_df["token"] == token) &
        (mentions_df["timestamp"] >= last_7d)
    ]
    return len(recent_mentions) == 0

def is_hot(token, mentions_df, current_window):
    authors = mentions_df.loc[
        (mentions_df["token"] == token) &
        (mentions_df["timestamp"].between(*current_window)),
        "author"
    ].unique()
    return len(authors) >= 3
