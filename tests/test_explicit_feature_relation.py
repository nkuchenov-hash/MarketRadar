from server import mobile_cloud as m

def test_missing_feature_can_be_verified_in_own_explicit_statement():
    q="Устройство Wi-Fi с VoiceLink"
    row={"title":"Устройство Novex Wi-Fi","context":"Встроен VoiceLink"}
    assert m.retail_card_match(q,row)
    assert m.strong_retail_listing_identity(q,row)
    assert m.retail_card_match("Устройство Wi-Fi поддерживает VoiceLink",{**row,"context":"Поддерживает VoiceLink"}) is False
    assert m.retail_card_match("Устройство Wi-Fi работает с VoiceLink",{**row,"context":"Поддерживает VoiceLink"})
    assert m.retail_card_match("Устройство с Wi-Fi VoiceLink",row)
    for context in ("Не работает с VoiceLink","VoiceLink","Работает с VoiceLink","Совместим с VoiceLink","Другой прибор поддерживает VoiceLink",
                    "Поддерживает VoiceLink опционально","Поддерживает VoiceLink, но не сейчас",
                    "Поддерживает другое устройство VoiceLink","Совместим с OtherLink"):
        assert not m.retail_card_match(q,{**row,"context":context}),context

def test_explicit_feature_not_a_replacement_for_primary_or_model_or_quantity():
    q="Устройство Wi-Fi с VoiceLink"
    row={"title":"Компонент Novex Wi-Fi","context":"Поддерживает VoiceLink"}
    assert not m.retail_card_match(q,row)
    row["title"]="Устройство Novex Wi-Fi"
    assert not m.retail_card_match(q+" 4 шт",row)
    assert not m.retail_card_match("Устройство ABX-4172 с VoiceLink",row)
    assert not m.retail_card_match("Устройство для VoiceLink",row)
