from novelpromptcli import storage


def test_slugify_handles_unicode():
    assert storage.slugify("图书馆 的 争执") == "图书馆-的-争执"


def test_auto_filename_contains_extension():
    name = storage.auto_filename("A short story")
    assert name.endswith(".md")


def test_save_text_creates_unique_files(tmp_path):
    path1 = storage.save_text("hello", directory=tmp_path, filename="story", extension="md")
    path2 = storage.save_text("hello again", directory=tmp_path, filename="story", extension="md")
    assert path1.exists()
    assert path2.exists()
    assert path1 != path2
